"""VTE 2.91 terminal pane: Standard vs Easy mode key handling, safe paste, DnD, URL/path links."""
import os
import shlex
import shutil
from urllib.parse import unquote, urlparse

import gi

from nfua_terminal.gi_setup import ensure_vte_typelib  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
ensure_vte_typelib()
from gi.repository import Gdk, GLib, Gtk, Pango, Vte  # noqa: E402

from nfua_common import scale  # noqa: E402
from nfua_terminal import cheatsheet, paste_guard, theme_gtk  # noqa: E402
from nfua_terminal.ui import dialogs  # noqa: E402

PCRE2_MULTILINE = 0x00000400
PCRE2_CASELESS = 0x00000008

URL_REGEX = r"(?:https?|ftp|file)://[^\s<>'\"\)\]]+"
PATH_REGEX = r"(?:~|/)[A-Za-z0-9._+/~-]+"

HELPERS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "helpers")


def default_shell():
    sh = os.environ.get("SHELL") or "/bin/bash"
    if os.path.isfile(sh) and os.access(sh, os.X_OK):
        return sh
    for cand in ("/bin/bash", "/bin/sh"):
        if os.path.isfile(cand):
            return cand
    return "/bin/sh"


def child_environ():
    """Clean environment for spawned shells (strips agent markers, adds helpers at end of PATH)."""
    env = scale.child_env(drop_prefixes=("NFUA_TERMINAL_",))
    env.setdefault("TERM", "xterm-256color")
    env.setdefault("COLORTERM", "truecolor")
    cur_path = env.get("PATH") or "/usr/local/bin:/usr/bin:/bin"
    parts = [p for p in cur_path.split(os.pathsep) if p]
    if os.path.isdir(HELPERS_DIR) and HELPERS_DIR not in parts:
        parts.append(HELPERS_DIR)
    env["PATH"] = os.pathsep.join(parts)
    return ["%s=%s" % (k, v) for k, v in env.items()]


def uri_to_local_path(uri):
    if not uri:
        return None
    if uri.startswith("file://"):
        try:
            path, _host = GLib.filename_from_uri(uri)
            return path
        except GLib.Error:
            parsed = urlparse(uri)
            return unquote(parsed.path)
    return None


class TerminalPane(Gtk.Box):
    """Single terminal pane wrapping Vte.Terminal + vertical scrollbar + focus accent bar."""

    def __init__(self, pane_id, callbacks, cfg):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.pane_id = pane_id
        self.callbacks = callbacks
        self.cfg = dict(cfg)
        self.child_pid = -1
        self._font_zoom = 0
        self._exited = False
        self._match_tags = {}

        self.get_style_context().add_class("nfua-pane-idle")

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.vte = Vte.Terminal()
        self.vte.set_hexpand(True)
        self.vte.set_vexpand(True)
        self.vte.set_allow_hyperlink(True)
        self.vte.set_scroll_on_output(False)
        self.vte.set_scroll_on_keystroke(True)
        self.vte.set_mouse_autohide(True)

        vadj = self.vte.get_vadjustment()
        self.scrollbar = Gtk.Scrollbar.new(Gtk.Orientation.VERTICAL, vadj)

        row.pack_start(self.vte, True, True, 0)
        row.pack_start(self.scrollbar, False, False, 0)
        self.pack_start(row, True, True, 0)

        self._setup_matches()
        self._setup_dnd()
        self._connect_signals()
        self.apply_settings(self.cfg)

    def _setup_matches(self):
        for kind, pattern in (("url", URL_REGEX), ("path", PATH_REGEX)):
            try:
                rx = Vte.Regex.new_for_match(pattern, -1, PCRE2_MULTILINE)
                tag = self.vte.match_add_regex(rx, 0)
                self.vte.match_set_cursor_name(tag, "pointer")
                self._match_tags[tag] = kind
            except GLib.Error:
                pass

    def _setup_dnd(self):
        self.vte.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        self.vte.drag_dest_add_uri_targets()
        self.vte.drag_dest_add_text_targets()
        self.vte.connect("drag-data-received", self._on_drag_data_received)

    def _connect_signals(self):
        self.vte.connect("key-press-event", self._on_key_press)
        self.vte.connect("button-press-event", self._on_button_press)
        self.vte.connect("child-exited", self._on_child_exited)
        self.vte.connect("window-title-changed", lambda _v: self._notify_title())
        self.vte.connect("current-directory-uri-changed", lambda _v: self._notify_title())
        self.vte.connect("focus-in-event", self._on_focus_in)
        self.vte.connect("focus-out-event", self._on_focus_out)

    def _on_focus_in(self, *_args):
        ctx = self.get_style_context()
        ctx.remove_class("nfua-pane-idle")
        ctx.add_class("nfua-pane-focused")
        cb = self.callbacks.get("on_focus")
        if cb:
            cb(self)
        return False

    def _on_focus_out(self, *_args):
        ctx = self.get_style_context()
        ctx.remove_class("nfua-pane-focused")
        ctx.add_class("nfua-pane-idle")
        return False

    def _notify_title(self):
        cb = self.callbacks.get("on_title")
        if cb:
            cb(self)

    def spawn(self, cwd=None, argv=None):
        """Spawn the shell or command asynchronously via Vte.Terminal.spawn_async."""
        home = os.path.expanduser("~")
        work_dir = cwd if (cwd and os.path.isdir(cwd) and os.access(cwd, os.X_OK)) else home
        cmd = list(argv) if argv else [default_shell()]
        self._spawn_retry = (work_dir != home, cmd)
        flags = GLib.SpawnFlags.SEARCH_PATH
        self.vte.spawn_async(
            pty_flags=Vte.PtyFlags.DEFAULT,
            working_directory=work_dir,
            argv=cmd,
            envv=child_environ(),
            spawn_flags=flags,
            child_setup=None,
            timeout=-1,
            cancellable=None,
            callback=self._on_spawn_done,
        )

    def _on_spawn_done(self, _vte, pid, error, *_user_data):
        if error:
            can_retry, cmd = getattr(self, "_spawn_retry", (False, None))
            if can_retry:
                self._spawn_retry = (False, None)
                self.spawn(cwd=os.path.expanduser("~"), argv=cmd)
                return
            msg = "\r\n[nfua-terminal: failed to start process: %s]\r\n" % error.message
            self.vte.feed(msg.encode("utf-8"))
            self.child_pid = -1
        else:
            self._spawn_retry = (False, None)
            self.child_pid = int(pid)

    def _on_child_exited(self, _vte, _status):
        self._exited = True
        self.child_pid = -1
        cb = self.callbacks.get("on_exit")
        if cb:
            cb(self)

    def current_dir(self):
        uri = self.vte.get_current_directory_uri()
        p = uri_to_local_path(uri)
        if p and os.path.isdir(p):
            return p
        if self.child_pid > 0:
            try:
                p = os.readlink("/proc/%d/cwd" % self.child_pid)
                if os.path.isdir(p):
                    return p
            except OSError:
                pass
        return os.path.expanduser("~")

    def title_text(self):
        t = (self.vte.get_window_title() or "").strip()
        if t:
            return t
        cwd = self.current_dir()
        home = os.path.expanduser("~")
        if cwd == home:
            return "~"
        return os.path.basename(cwd) or cwd

    def has_foreground_child(self):
        """True if a process other than the direct shell is in the PTY foreground group."""
        if self._exited or self.child_pid <= 0:
            return False
        pty = self.vte.get_pty()
        if pty is None:
            return False
        try:
            fd = pty.get_fd()
            fg = os.tcgetpgrp(fd)
            return fg > 0 and fg != self.child_pid
        except OSError:
            return False

    def copy_selection(self):
        if hasattr(self.vte, "copy_clipboard_format"):
            self.vte.copy_clipboard_format(Vte.Format.TEXT)
        else:
            self.vte.copy_clipboard()

    def paste_clipboard(self, guarded=False, selection=None):
        if not guarded:
            if selection == Gdk.SELECTION_PRIMARY:
                self.vte.paste_primary()
            else:
                self.vte.paste_clipboard()
            return
        cb = Gtk.Clipboard.get(selection or Gdk.SELECTION_CLIPBOARD)
        cb.request_text(self._on_clipboard_text)

    def _on_clipboard_text(self, _clipboard, text):
        if not text:
            return
        if not self.cfg.get("safe_paste_warn", True):
            self.vte.paste_text(text)
            return
        chk = paste_guard.inspect_paste(text)
        if not chk.needs_confirm:
            self.vte.paste_text(text)
            return
        parent = self.get_toplevel()
        choice = dialogs.confirm_paste_dialog(parent if isinstance(parent, Gtk.Window) else None, chk)
        if choice == "paste":
            self.vte.paste_text(text)
        elif choice == "paste_single":
            self.vte.paste_text(paste_guard.strip_trailing_newlines(text))

    def send_sigint(self):
        self.vte.feed_child(b"\x03")

    def clear_terminal(self):
        # Send form-feed (Ctrl+L) when idle at shell, or reset scrollback cleanly
        self.vte.feed_child(b"\x0c")

    def run_edit_file(self, file_path):
        kind, argv = cheatsheet.build_shell_edit_command(file_path)
        if not kind or not argv:
            self._notify_info("No Editor Available", "Install micro, nfua-notepad, or nano to edit files.")
            return
        if kind == "gui":
            from nfua_common import restart
            restart.launch(argv, env=scale.child_env())
            return
        open_tab = self.callbacks.get("on_open_command_tab")
        if open_tab:
            open_tab(argv, cwd=self.current_dir())
            return
        if cheatsheet.open_in_notepad(file_path) is not None:
            return
        self._notify_info(
            "Cannot Open Editor",
            "No dedicated tab handler is available to launch the CLI editor safely.",
        )

    def _notify_info(self, title, body):
        parent = self.get_toplevel()
        dlg = Gtk.MessageDialog(
            transient_for=parent if isinstance(parent, Gtk.Window) else None,
            modal=True,
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.OK,
            text=title,
        )
        dlg.format_secondary_text(body)
        dlg.run()
        dlg.destroy()

    def _on_drag_data_received(self, _widget, _context, _x, _y, selection_data, _info, _time):
        uris = selection_data.get_uris()
        if uris:
            quoted = []
            for u in uris:
                local = uri_to_local_path(u)
                quoted.append(shlex.quote(local if local else u))
            if quoted:
                self.vte.paste_text(" ".join(quoted) + " ")
            return
        text = selection_data.get_text()
        if text:
            if self.cfg.get("mode") == "easy" and self.cfg.get("safe_paste_warn", True):
                chk = paste_guard.inspect_paste(text)
                if chk.needs_confirm:
                    parent = self.get_toplevel()
                    choice = dialogs.confirm_paste_dialog(parent if isinstance(parent, Gtk.Window) else None, chk)
                    if choice == "cancel":
                        return
                    if choice == "paste_single":
                        text = paste_guard.strip_trailing_newlines(text)
            self.vte.paste_text(text)

    def _on_button_press(self, _widget, event):
        if event.button == 1 and (event.state & Gdk.ModifierType.CONTROL_MASK):
            matched, tag = self.vte.match_check_event(event)
            if matched:
                target = matched
                if self._match_tags.get(tag) == "path":
                    expanded = os.path.expanduser(matched)
                    if not os.path.isabs(expanded):
                        expanded = os.path.join(self.current_dir(), expanded)
                    target = expanded
                cheatsheet.open_uri(target)
                return True

        is_easy = self.cfg.get("mode", "easy") == "easy"
        if event.button == 2 and is_easy:
            self.paste_clipboard(guarded=True, selection=Gdk.SELECTION_PRIMARY)
            return True

        if event.button == 3:
            if is_easy and self.cfg.get("easy_right_click_paste", True) and not self.vte.get_has_selection():
                self.paste_clipboard(guarded=True)
                return True
            self._show_context_menu(event)
            return True
        return False

    def _show_context_menu(self, event):
        menu = Gtk.Menu()

        def add_item(label, cb, sensitive=True):
            it = Gtk.MenuItem(label=label)
            it.set_sensitive(sensitive)
            it.connect("activate", lambda _w: cb())
            menu.append(it)

        add_item("Copy", self.copy_selection, sensitive=self.vte.get_has_selection())
        is_easy = self.cfg.get("mode", "easy") == "easy"
        add_item("Paste", lambda: self.paste_clipboard(guarded=is_easy))
        add_item("Select All", self.vte.select_all)
        menu.append(Gtk.SeparatorMenuItem())
        add_item("Split Horizontal (Right)", lambda: self.callbacks["on_split"]("horizontal"))
        add_item("Split Vertical (Down)", lambda: self.callbacks["on_split"]("vertical"))
        add_item("Close Pane", lambda: self.callbacks["on_close_pane"](self))
        menu.append(Gtk.SeparatorMenuItem())
        add_item("Edit File...", lambda: self.callbacks["on_edit_file"]())
        add_item("Open Current Folder in Explorer", lambda: cheatsheet.open_in_explorer(self.current_dir()))
        add_item("Open in Notepad", lambda: self.callbacks["on_open_notepad"]())
        menu.append(Gtk.SeparatorMenuItem())
        add_item("Preferences...", lambda: self.callbacks["on_preferences"]())

        menu.show_all()
        menu.popup_at_pointer(event)

    def _on_key_press(self, _widget, event):
        state = event.state & Gtk.accelerator_get_default_mod_mask()
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        alt = bool(state & Gdk.ModifierType.MOD1_MASK)
        kv = event.keyval

        is_easy = self.cfg.get("mode", "easy") == "easy"

        if shift and not ctrl and not alt and kv in (Gdk.KEY_Insert, Gdk.KEY_KP_Insert):
            if is_easy:
                self.paste_clipboard(guarded=True, selection=Gdk.SELECTION_PRIMARY)
                return True
            return False

        if ctrl and not alt:
            # Zoom controls
            if kv in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
                self.adjust_zoom(1)
                return True
            if kv in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
                self.adjust_zoom(-1)
                return True
            if kv in (Gdk.KEY_0, Gdk.KEY_KP_0):
                self.adjust_zoom(0, reset=True)
                return True

            if shift:
                if kv in (Gdk.KEY_c, Gdk.KEY_C):
                    self.copy_selection()
                    return True
                if kv in (Gdk.KEY_v, Gdk.KEY_V):
                    self.paste_clipboard(guarded=is_easy)
                    return True
            else:
                if is_easy:
                    if kv in (Gdk.KEY_c, Gdk.KEY_C):
                        if self.vte.get_has_selection():
                            self.copy_selection()
                            return True
                        # No selection -> send SIGINT
                        self.send_sigint()
                        return True
                    if kv in (Gdk.KEY_v, Gdk.KEY_V):
                        self.paste_clipboard(guarded=True)
                        return True
        return False

    def adjust_zoom(self, delta, reset=False):
        self._font_zoom = 0 if reset else max(-5, min(16, self._font_zoom + delta))
        self.apply_font(self.cfg)

    def apply_settings(self, cfg):
        self.cfg = dict(cfg)
        self.vte.set_scrollback_lines(int(cfg.get("scrollback_lines", 10000)))
        self.vte.set_cursor_blink_mode(
            Vte.CursorBlinkMode.ON if cfg.get("cursor_blink", True) else Vte.CursorBlinkMode.OFF
        )
        shape_map = {
            "block": Vte.CursorShape.BLOCK,
            "ibeam": Vte.CursorShape.IBEAM,
            "underline": Vte.CursorShape.UNDERLINE,
        }
        self.vte.set_cursor_shape(shape_map.get(cfg.get("cursor_shape", "block"), Vte.CursorShape.BLOCK))
        self.vte.set_audible_bell(bool(cfg.get("audible_bell", False)))
        self.apply_font(cfg)
        self.apply_theme(cfg)

    def apply_font(self, cfg=None):
        cfg = cfg or self.cfg
        fam, _ui, sz, smooth = theme_gtk.resolve_mono_font(
            cfg.get("font_family", "default"),
            cfg.get("font_size", 11),
        )
        eff_size = max(6, min(48, sz + self._font_zoom))
        desc = Pango.FontDescription("%s %d" % (fam, eff_size))
        self.vte.set_font(desc)
        try:
            self.vte.set_font_options(theme_gtk.cairo_font_options(smooth))
        except (KeyError, TypeError, ImportError):
            pass

    def apply_theme(self, cfg=None):
        cfg = cfg or self.cfg
        colors = theme_gtk.palette_colors(cfg.get("theme", "follow"))
        fg = theme_gtk.gdk_rgba(colors["term_fg"])
        bg = theme_gtk.gdk_rgba(colors["term_bg"])
        palette = [theme_gtk.gdk_rgba(hx) for hx in colors["ansi"]]
        self.vte.set_colors(fg, bg, palette)
        self.vte.set_color_cursor(theme_gtk.gdk_rgba(colors["accent"]))
        self.vte.set_color_cursor_foreground(theme_gtk.gdk_rgba(colors["accent_text"]))
