"""Main GTK3 window for NFUA Terminal (`nfua-terminal`)."""
import itertools
import os
import re
import signal

import gi

from nfua_terminal.gi_setup import ensure_vte_typelib  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Pango", "1.0")
ensure_vte_typelib()
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango, Vte  # noqa: E402

from nfua_common import cli, fonts, instance, scale, theme  # noqa: E402
from nfua_common.gtk.instance import GLibLineServer  # noqa: E402

from nfua_terminal import APP, DISPLAY_NAME, cheatsheet, safety, settings, theme_gtk  # noqa: E402
from nfua_terminal.ui import dialogs, split_container, terminal_pane  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
SVG_ICON = os.path.join(HERE, "assets", "nfua-terminal.svg")
SOCK = instance.socket_path(APP)

PCRE2_MULTILINE = 0x00000400
PCRE2_CASELESS = 0x00000008


def load_app_icons():
    icons = []
    if not os.path.isfile(SVG_ICON):
        return icons
    for z in (16, 24, 32, 48, 64, 128):
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(SVG_ICON, z, z, True)
            if pb is not None:
                icons.append(pb)
        except GLib.Error:
            pass
    return icons


def monitor_workareas():
    """Return [(x, y, w, h), ...] work areas in logical pixels."""
    display = Gdk.Display.get_default()
    if display is None:
        return [(0, 0, 1280, 720)]
    out = []
    n = display.get_n_monitors()
    for i in range(n):
        mon = display.get_monitor(i)
        wa = mon.get_workarea()
        item = (int(wa.x), int(wa.y), int(wa.width), int(wa.height))
        if mon.is_primary():
            out.insert(0, item)
        else:
            out.append(item)
    return out or [(0, 0, 1280, 720)]


class TerminalWindow(Gtk.Window):
    """Main tabbed & split-pane NFUA Terminal window."""

    def __init__(self, initial_cwd=None, initial_cmd=None, mode_override=None, initial_title=None):
        super().__init__(title=initial_title or DISPLAY_NAME)
        self._initial_title = initial_title
        self.set_wmclass(APP, APP)
        self.set_role(APP)
        icons = load_app_icons()
        if icons:
            self.set_icon_list(icons)
        self.get_style_context().add_class("nfua-terminal-window")

        self.cfg = settings.load()
        if mode_override in ("standard", "easy"):
            self.cfg["mode"] = mode_override
        self._pane_seq = itertools.count(1)
        self._css_provider = Gtk.CssProvider()
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, self._css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 10
            )

        self._restore_geometry()
        self._build_ui()
        self._apply_look()
        self._setup_watchers()

        self.connect("key-press-event", self._on_window_key)
        self.connect("delete-event", self._on_delete)
        self.connect("destroy", self._on_destroy)

        self.new_tab(cwd=initial_cwd, argv=initial_cmd)
        self.show_all()
        self._sync_mode_ui()
        self.search_bar.set_visible(False)

    def _restore_geometry(self):
        geom = settings.load_window_geometry(monitor_workareas())
        if geom is None:
            self.set_default_size(920, 580)
            return
        x, y, w, h, maximized = geom
        self.set_default_size(w, h)
        self.move(x, y)
        if maximized:
            self.maximize()

    def _save_geometry(self):
        if safety.gate(settings.windows_path()):
            return
        st = self.get_window().get_state() if self.get_window() else 0
        maximized = bool(st & Gdk.WindowState.MAXIMIZED)
        x, y = self.get_position()
        w, h = self.get_size()
        settings.save_window_geometry(x, y, w, h, maximized=maximized)

    def _build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(root)

        # ---- Optional Beginner Helper Bar (Easy Mode, off by default)
        self.helper_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.helper_bar.get_style_context().add_class("nfua-helperbar")
        self.helper_bar.pack_start(self._mk_btn("New Tab", "Open a new terminal tab", lambda: self.new_tab()), False, False, 0)
        self.helper_bar.pack_start(self._mk_btn("Split", "Split current pane", lambda: self.split_active("horizontal")), False, False, 0)
        self.helper_bar.pack_start(self._mk_btn("Find", "Search scrollback (Ctrl+F)", self.toggle_search), False, False, 0)
        self.helper_bar.pack_start(self._mk_btn("Edit File...", "Edit a file with micro or Notepad", self.prompt_edit_file), False, False, 0)
        self.helper_bar.pack_start(self._mk_btn("Clear", "Clear screen (clear)", self.clear_active), False, False, 0)
        self.helper_bar.pack_start(self._mk_btn("Explorer", "Open current folder in Explorer", self.open_current_folder), False, False, 0)
        self.helper_bar.pack_start(self._mk_btn("Cheat Sheet", "Classic → Linux command guide", self.show_cheatsheet), False, False, 0)

        self.helper_hint = Gtk.Label(label="Easy Mode: Ctrl+C copy/interrupt · Ctrl+V safe paste · `edit <file>`")
        self.helper_hint.set_xalign(1.0)
        self.helper_bar.pack_end(self.helper_hint, True, True, 4)
        root.pack_start(self.helper_bar, False, False, 0)

        # ---- Search Overlay Bar (Ctrl+F)
        self.search_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.search_bar.get_style_context().add_class("nfua-searchbar")
        self.search_entry = Gtk.Entry()
        self.search_entry.set_placeholder_text("Search terminal scrollback...")
        self.search_entry.get_style_context().add_class("nfua-entry")
        self.search_entry.set_width_chars(28)
        self.search_entry.connect("changed", self._on_search_changed)
        self.search_entry.connect("activate", lambda _w: self.find_next())
        self.search_entry.connect("key-press-event", self._on_search_key)

        self.search_case_chk = Gtk.CheckButton(label="Match case")
        self.search_case_chk.connect("toggled", lambda _w: self._on_search_changed(self.search_entry))

        self.search_prev_btn = self._mk_btn("▲ Prev", "Previous match", self.find_prev)
        self.search_next_btn = self._mk_btn("▼ Next", "Next match", self.find_next)
        self.search_close_btn = self._mk_btn("✕", "Close search (Esc)", self.close_search)

        self.search_bar.pack_start(Gtk.Label(label="Find:"), False, False, 0)
        self.search_bar.pack_start(self.search_entry, False, False, 0)
        self.search_bar.pack_start(self.search_case_chk, False, False, 0)
        self.search_bar.pack_start(self.search_prev_btn, False, False, 0)
        self.search_bar.pack_start(self.search_next_btn, False, False, 0)
        self.search_bar.pack_end(self.search_close_btn, False, False, 0)
        root.pack_start(self.search_bar, False, False, 0)

        # ---- Unified Modern Tab Strip + Notebook
        self.notebook = Gtk.Notebook()
        self.notebook.get_style_context().add_class("nfua-notebook")
        self.notebook.set_scrollable(True)
        self.notebook.connect("switch-page", self._on_tab_switched)

        self.tab_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.tab_actions.get_style_context().add_class("nfua-tabstrip-actions")

        self.new_tab_btn = self._mk_btn("+", "New Tab (Ctrl+Shift+T)", lambda: self.new_tab(), extra_class="nfua-tabbar-btn")
        self.split_h_btn = self._mk_btn("◫", "Split Horizontal (Ctrl+Shift+O)", lambda: self.split_active("horizontal"), extra_class="nfua-tabbar-btn")
        self.split_v_btn = self._mk_btn("⬒", "Split Vertical (Ctrl+Shift+E)", lambda: self.split_active("vertical"), extra_class="nfua-tabbar-btn")
        self.find_btn = self._mk_btn("Find", "Find in Scrollback (Ctrl+F)", self.toggle_search, extra_class="nfua-tabbar-btn")

        self.mode_btn = Gtk.Button()
        self.mode_btn.set_can_focus(False)
        self.mode_btn.connect("clicked", lambda _w: self.toggle_mode())

        self.cheat_btn = self._mk_btn("?", "Classic → Linux Cheat Sheet", self.show_cheatsheet, extra_class="nfua-tabbar-btn")

        self.menu_btn = Gtk.MenuButton()
        self.menu_btn.set_label("☰")
        self.menu_btn.set_can_focus(False)
        self.menu_btn.get_style_context().add_class("nfua-btn")
        self.menu_btn.get_style_context().add_class("nfua-tabbar-btn")
        self.menu_btn.set_tooltip_text("Terminal Menu")
        self.menu_btn.set_popup(self._build_app_menu())

        for w in (self.new_tab_btn, self.split_h_btn, self.split_v_btn, self.find_btn,
                  self.mode_btn, self.cheat_btn, self.menu_btn):
            self.tab_actions.pack_start(w, False, False, 0)
        self.tab_actions.show_all()
        self.notebook.set_action_widget(self.tab_actions, Gtk.PackType.END)

        root.pack_start(self.notebook, True, True, 0)

    def _mk_btn(self, label, tip, cb, extra_class=None):
        b = Gtk.Button(label=label)
        b.set_can_focus(False)
        b.set_tooltip_text(tip)
        b.get_style_context().add_class("nfua-btn")
        if extra_class:
            b.get_style_context().add_class(extra_class)
        b.connect("clicked", lambda _w: cb())
        return b

    def _build_app_menu(self):
        menu = Gtk.Menu()

        def item(label, cb):
            it = Gtk.MenuItem(label=label)
            it.connect("activate", lambda _w: cb())
            menu.append(it)
            return it

        item("New Tab (Ctrl+Shift+T)", lambda: self.new_tab())
        item("Split Horizontal (Ctrl+Shift+O)", lambda: self.split_active("horizontal"))
        item("Split Vertical (Ctrl+Shift+E)", lambda: self.split_active("vertical"))
        item("Find in Scrollback (Ctrl+F)", self.toggle_search)
        menu.append(Gtk.SeparatorMenuItem())
        item("Toggle Easy / Standard Mode", self.toggle_mode)
        item("Toggle Beginner Helper Bar", self.toggle_helper_bar)
        self.suggestions_menu_item = item("Suggestions: On", self.toggle_suggestions)
        menu.append(Gtk.SeparatorMenuItem())
        item("Edit File...", self.prompt_edit_file)
        item("Open Current Folder in Explorer", self.open_current_folder)
        item("Open in Notepad", self.prompt_open_notepad)
        item("Command Cheat Sheet", self.show_cheatsheet)
        menu.append(Gtk.SeparatorMenuItem())
        item("Preferences...", self.show_preferences)
        menu.append(Gtk.SeparatorMenuItem())
        item("Keyboard Shortcuts & About...", self.show_about)
        menu.show_all()
        return menu

    def _setup_watchers(self):
        self._unsub_theme = theme.on_change(lambda: GLib.idle_add(self._apply_look))
        self._unsub_fonts = fonts.on_change(lambda: GLib.idle_add(self._apply_look))

    def _apply_look(self):
        colors = theme_gtk.palette_colors(self.cfg.get("theme", "follow"))
        _mono, ui_fam, _sz, smooth = theme_gtk.resolve_mono_font(
            self.cfg.get("font_family", "default"),
            self.cfg.get("font_size", 11),
        )
        css = theme_gtk.build_css(colors, ui_font_family=ui_fam, smooth=smooth)
        self._css_provider.load_from_data(css.encode("utf-8"))
        gtk_settings = Gtk.Settings.get_default()
        if gtk_settings is not None:
            gtk_settings.set_property("gtk-xft-antialias", 1 if smooth else 0)
            gtk_settings.set_property("gtk-xft-hinting", 1)
            gtk_settings.set_property("gtk-xft-hintstyle", "hintslight" if smooth else "hintfull")
        for pane in self.all_panes():
            pane.apply_settings(self.cfg)
        return False

    def _sync_mode_ui(self):
        is_easy = self.cfg.get("mode", "easy") == "easy"
        ctx = self.mode_btn.get_style_context()
        ctx.remove_class("nfua-mode-easy")
        ctx.remove_class("nfua-mode-standard")
        if is_easy:
            self.mode_btn.set_label("Mode: Easy")
            self.mode_btn.set_tooltip_text(
                "Easy / Notepad Mode active: Ctrl+C smart copy/interrupt, Ctrl+V safe paste (click for Standard Linux)"
            )
            ctx.add_class("nfua-mode-easy")
        else:
            self.mode_btn.set_label("Mode: Standard")
            self.mode_btn.set_tooltip_text(
                "Standard Linux Mode active: Ctrl+C sends SIGINT, Ctrl+V raw (click for Easy / Notepad Mode)"
            )
            ctx.add_class("nfua-mode-standard")
        ctx.add_class("nfua-tabbar-btn")
        show_helper = is_easy and bool(self.cfg.get("helper_bar", False))
        self.helper_bar.set_visible(show_helper)
        if hasattr(self, "suggestions_menu_item"):
            sug_on = bool(self.cfg.get("suggestions", True))
            self.suggestions_menu_item.set_label("Suggestions: On" if sug_on else "Suggestions: Off")
        for pane in self.all_panes():
            pane.apply_settings(self.cfg)

    def _persist_settings(self, changes):
        self.cfg.update(changes)
        if not safety.gate(settings.path()):
            self.cfg = settings.save(changes)
        self._sync_mode_ui()
        self._apply_look()

    def set_mode(self, mode):
        if mode not in ("standard", "easy"):
            return False
        self._persist_settings({"mode": mode})
        return True

    def toggle_mode(self):
        cur = self.cfg.get("mode", "easy")
        self.set_mode("standard" if cur == "easy" else "easy")

    def toggle_helper_bar(self):
        cur = bool(self.cfg.get("helper_bar", False))
        if self.cfg.get("mode", "easy") != "easy":
            self._persist_settings({"mode": "easy", "helper_bar": True})
        else:
            self._persist_settings({"helper_bar": not cur})

    def toggle_suggestions(self):
        cur = bool(self.cfg.get("suggestions", True))
        self._persist_settings({"suggestions": not cur})

    def _make_pane(self, cwd=None, argv=None):
        pid = next(self._pane_seq)
        callbacks = {
            "on_focus": self._on_pane_focus,
            "on_title": self._on_pane_title,
            "on_exit": self._on_pane_exit,
            "on_split": self.split_active,
            "on_close_pane": self.close_pane,
            "on_edit_file": self.prompt_edit_file,
            "on_open_command_tab": lambda argv, cwd=None: self.new_tab(cwd=cwd, argv=argv),
            "on_open_notepad": self.prompt_open_notepad,
            "on_preferences": self.show_preferences,
        }
        pane = terminal_pane.TerminalPane(pid, callbacks, self.cfg)
        pane.spawn(cwd=cwd, argv=argv)
        return pane

    def new_tab(self, cwd=None, argv=None):
        if cwd is None:
            ap = self.active_pane()
            if ap is not None:
                cwd = ap.current_dir()
        pane = self._make_pane(cwd=cwd, argv=argv)
        container = split_container.SplitTabContainer(pane)
        tab_box, tab_lbl = self._build_tab_header(container, pane.title_text())
        container._tab_label = tab_lbl
        idx = self.notebook.append_page(container, tab_box)
        self.notebook.set_tab_reorderable(container, True)
        self.notebook.show_all()
        self.notebook.set_current_page(idx)
        pane.vte.grab_focus()
        return container

    def _build_tab_header(self, container, title):
        eb = Gtk.EventBox()
        eb.set_visible_window(False)
        eb.connect("button-press-event", lambda _w, ev: self._on_tab_click(ev, container))
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        lbl = Gtk.Label(label=title)
        lbl.set_max_width_chars(24)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        close_btn = Gtk.Button(label="×")
        close_btn.set_relief(Gtk.ReliefStyle.NONE)
        close_btn.set_can_focus(False)
        close_btn.get_style_context().add_class("nfua-tab-close")
        close_btn.connect("clicked", lambda _w: self.close_tab(container))
        box.pack_start(lbl, True, True, 0)
        box.pack_start(close_btn, False, False, 0)
        eb.add(box)
        eb.show_all()
        return eb, lbl

    def _on_tab_click(self, event, container):
        if event.button == 2:
            self.close_tab(container)
            return True
        return False

    def current_container(self):
        idx = self.notebook.get_current_page()
        if idx < 0:
            return None
        return self.notebook.get_nth_page(idx)

    def active_pane(self):
        c = self.current_container()
        return c.active_pane() if c else None

    def all_panes(self):
        out = []
        for i in range(self.notebook.get_n_pages()):
            c = self.notebook.get_nth_page(i)
            out.extend(c.all_panes())
        return out

    def split_active(self, orientation="horizontal"):
        c = self.current_container()
        ap = c.active_pane() if c else None
        if not c or not ap:
            return
        new_p = self._make_pane(cwd=ap.current_dir())
        c.split_pane(ap, new_p, orientation)

    def _confirm_close_running(self, panes, kind="tab"):
        if not self.cfg.get("confirm_close_running", True):
            return True
        if not any(p.has_foreground_child() for p in panes):
            return True
        titles = {
            "pane": ("Close split pane with running command?", "A command is still running inside this pane."),
            "tab": ("Close tab with running command?", "A command is still running inside this tab."),
            "window": ("Close terminal window with running command?", "A command is still running inside this terminal."),
        }
        heading, body = titles.get(kind, titles["tab"])
        dlg = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.YES_NO,
            text=heading,
        )
        dlg.format_secondary_text(body)
        resp = dlg.run()
        dlg.destroy()
        return resp == Gtk.ResponseType.YES

    def close_pane(self, pane):
        for i in range(self.notebook.get_n_pages()):
            c = self.notebook.get_nth_page(i)
            if pane.pane_id in c.panes:
                if len(c.panes) > 1:
                    if not self._confirm_close_running([pane], kind="pane"):
                        return False
                    c.close_pane(pane.pane_id)
                else:
                    self.close_tab(c, confirm=True)
                return True
        return False

    def close_tab(self, container, confirm=True):
        if confirm and not self._confirm_close_running(container.all_panes(), kind="tab"):
            return False
        idx = self.notebook.page_num(container)
        if idx >= 0:
            self.notebook.remove_page(idx)
        if self.notebook.get_n_pages() == 0:
            self._closing_last_tab = True
            self.close()
        return True

    def _on_pane_focus(self, pane):
        for i in range(self.notebook.get_n_pages()):
            c = self.notebook.get_nth_page(i)
            if pane.pane_id in c.panes:
                c.set_active_pane(pane)
                self._update_titles(c)
                break

    def _on_pane_title(self, pane):
        for i in range(self.notebook.get_n_pages()):
            c = self.notebook.get_nth_page(i)
            if pane.pane_id in c.panes:
                self._update_titles(c)
                break

    def _update_titles(self, container):
        ap = container.active_pane()
        if not ap:
            return
        t = ap.title_text()
        if hasattr(container, "_tab_label"):
            container._tab_label.set_text(t)
        if container is self.current_container():
            self.set_title(self._initial_title or ("%s — %s" % (t, DISPLAY_NAME)))

    def _on_tab_switched(self, _nb, page, _idx):
        self._update_titles(page)
        ap = page.active_pane()
        if ap:
            GLib.idle_add(ap.vte.grab_focus)

    def _on_pane_exit(self, pane):
        for i in range(self.notebook.get_n_pages()):
            c = self.notebook.get_nth_page(i)
            if pane.pane_id in c.panes:
                if len(c.panes) > 1:
                    c.close_pane(pane.pane_id)
                else:
                    self.close_tab(c, confirm=False)
                return

    # ---- Search overlay
    def toggle_search(self):
        if self.search_bar.get_visible():
            self.close_search()
        else:
            self.search_bar.set_visible(True)
            self.search_entry.grab_focus()

    def close_search(self):
        self.search_bar.set_visible(False)
        ap = self.active_pane()
        if ap:
            ap.vte.search_set_regex(None, 0)
            ap.vte.grab_focus()

    def _on_search_changed(self, _entry):
        ap = self.active_pane()
        if not ap:
            return
        q = self.search_entry.get_text()
        if not q:
            ap.vte.search_set_regex(None, 0)
            return
        flags = PCRE2_MULTILINE
        if not self.search_case_chk.get_active():
            flags |= PCRE2_CASELESS
        try:
            rx = Vte.Regex.new_for_search(re.escape(q), -1, flags)
            ap.vte.search_set_regex(rx, 0)
            ap.vte.search_set_wrap_around(True)
        except GLib.Error:
            pass

    def _on_search_key(self, _w, event):
        if event.keyval == Gdk.KEY_Escape:
            self.close_search()
            return True
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and (event.state & Gdk.ModifierType.SHIFT_MASK):
            self.find_prev()
            return True
        return False

    def find_next(self):
        ap = self.active_pane()
        if ap:
            ap.vte.search_find_next()

    def find_prev(self):
        ap = self.active_pane()
        if ap:
            ap.vte.search_find_previous()

    # ---- Helper actions
    def clear_active(self):
        ap = self.active_pane()
        if ap:
            ap.clear_terminal()
            ap.vte.grab_focus()

    def open_current_folder(self):
        ap = self.active_pane()
        cheatsheet.open_in_explorer(ap.current_dir() if ap else os.path.expanduser("~"))

    def _pick_file_dialog(self, title):
        ap = self.active_pane()
        cwd = ap.current_dir() if ap else os.path.expanduser("~")
        dlg = Gtk.FileChooserDialog(
            title=title,
            transient_for=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        if os.path.isdir(cwd):
            dlg.set_current_folder(cwd)
        resp = dlg.run()
        chosen = dlg.get_filename() if resp == Gtk.ResponseType.OK else None
        dlg.destroy()
        return chosen

    def prompt_edit_file(self):
        chosen = self._pick_file_dialog("Edit File")
        ap = self.active_pane()
        if chosen and ap:
            ap.run_edit_file(chosen)

    def prompt_open_notepad(self):
        chosen = self._pick_file_dialog("Open in Notepad")
        if chosen:
            cheatsheet.open_in_notepad(chosen)

    def show_cheatsheet(self):
        pop = dialogs.CheatSheetPopover(relative_to=self.cheat_btn)
        pop.popup()

    def show_preferences(self):
        dlg = dialogs.PreferencesDialog(self, self.cfg)
        resp = dlg.run()
        vals = dlg.values() if resp == Gtk.ResponseType.OK else None
        dlg.destroy()
        if vals:
            self._persist_settings(vals)

    def show_about(self):
        icon_pb = None
        for pb in load_app_icons():
            if pb.get_width() >= 48:
                icon_pb = pb
                break
        dialogs.show_about_dialog(self, icon_pixbuf=icon_pb)

    # ---- Keyboard shortcuts at window level
    def _on_window_key(self, _w, event):
        state = event.state & Gtk.accelerator_get_default_mod_mask()
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        kv = event.keyval

        if ctrl and shift:
            if kv in (Gdk.KEY_t, Gdk.KEY_T):
                self.new_tab()
                return True
            if kv in (Gdk.KEY_w, Gdk.KEY_W):
                c = self.current_container()
                if c:
                    self.close_tab(c)
                return True
            if kv in (Gdk.KEY_o, Gdk.KEY_O):
                self.split_active("horizontal")
                return True
            if kv in (Gdk.KEY_e, Gdk.KEY_E):
                self.split_active("vertical")
                return True
            if kv in (Gdk.KEY_f, Gdk.KEY_F):
                self.toggle_search()
                return True
        if ctrl and not shift:
            if kv in (Gdk.KEY_f, Gdk.KEY_F):
                self.toggle_search()
                return True
            if kv in (Gdk.KEY_w, Gdk.KEY_W):
                ap = self.active_pane()
                if ap:
                    self.close_pane(ap)
                return True
            if kv == Gdk.KEY_Tab:
                c = self.current_container()
                if c:
                    c.focus_cycle(1)
                return True
            if kv == Gdk.KEY_Page_Up:
                self.notebook.prev_page()
                return True
            if kv == Gdk.KEY_Page_Down:
                self.notebook.next_page()
                return True
        return False

    def status_dict(self):
        st = {
            "visible": self.get_visible(),
            "mode": self.cfg.get("mode", "easy"),
            "tabs": self.notebook.get_n_pages(),
            "panes": len(self.all_panes()),
            "helper_bar": self.helper_bar.get_visible(),
            "suggestions": bool(self.cfg.get("suggestions", True)),
            "font_family": self.cfg.get("font_family", "default"),
            "font_size": self.cfg.get("font_size", 11),
            "font_smoothing": fonts.smoothing(),
        }
        st.update(theme.status_fields("apps", has_light=True, setting=self.cfg.get("theme", "follow")))
        return st

    def _on_delete(self, *_args):
        if not getattr(self, "_closing_last_tab", False):
            if not self._confirm_close_running(self.all_panes(), kind="window"):
                return True
        self._save_geometry()
        return False

    def _on_destroy(self, *_args):
        for unsub in (getattr(self, "_unsub_theme", None), getattr(self, "_unsub_fonts", None)):
            if unsub:
                try:
                    unsub()
                except Exception:
                    pass


def make_line_handler(win):
    """Build the 2-arg GLibLineServer command callback for `win`."""
    def apply_setting(key, value):
        if key not in settings.KEYS:
            raise cli.Bad("unknown key %r" % key)
        parsed = settings.KEYS[key].parse(value)
        win._persist_settings({key: parsed})
        return parsed

    def handle_line(line, _pid=None):
        if line == "SHOW":
            win.present()
            return "OK"
        if line == "QUIT":
            GLib.idle_add(Gtk.main_quit)
            return "OK"
        reply = cli.serve_hook(
            line,
            settings.KEYS,
            settings=lambda: dict(win.cfg),
            apply=apply_setting,
            state=win.status_dict,
        )
        if reply is not None:
            return reply
        return "ERR unknown command"

    return handle_line


def run_gui(cwd=None, cmd=None, mode_override=None, title=None):
    """Run the GTK3 main loop with GLibLineServer for CLI hooks."""
    win = TerminalWindow(initial_cwd=cwd, initial_cmd=cmd, mode_override=mode_override, initial_title=title)
    srv = GLibLineServer(SOCK, make_line_handler(win))
    listening = srv.listen()

    win.connect("destroy", lambda *_a: Gtk.main_quit())
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, lambda *_a: (Gtk.main_quit(), False)[1])

    try:
        Gtk.main()
    finally:
        if listening:
            srv.close()
    return 0
