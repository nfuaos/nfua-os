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
from nfua_terminal import (  # noqa: E402
    cheatsheet,
    paste_guard,
    prompt_state,
    shell_init,
    suggestions,
    theme_gtk,
)
from nfua_terminal.ui import dialogs, suggest_overlay  # noqa: E402

PCRE2_MULTILINE = 0x00000400
PCRE2_CASELESS = 0x00000008

URL_REGEX = r"(?:https?|ftp|file)://[^\s<>'\"\)\]]+"
PATH_REGEX = r"(?:~|/)[A-Za-z0-9._+/~-]+"

HELPERS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "helpers")

_TERMPROP_CMDSTART = "vte.ext.nfua.cmdstart"
_TERMPROP_PS2 = "vte.ext.nfua.ps2"
try:
    if hasattr(Vte, "install_termprop"):
        for _tp_name in (_TERMPROP_CMDSTART, _TERMPROP_PS2):
            if not Vte.query_termprop(_tp_name)[0]:
                Vte.install_termprop(_tp_name, Vte.PropertyType.VALUELESS, Vte.PropertyFlags.NONE)
except Exception:
    pass


def _unpack_vte_text(res):
    if isinstance(res, tuple):
        return res[0] or ""
    return res or ""


def _unpack_termprop_uint(res):
    if isinstance(res, tuple):
        if len(res) >= 2 and isinstance(res[0], bool):
            return res[1] if res[0] else None
        return res[0]
    return res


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
        self._has_focus = True
        self._refresh_timer_id = 0
        self._dismissed_for_input = None
        self._last_input_text = ""
        self._last_at_eol = False
        self._last_cursor_pos = (0, 0)
        self._last_analysis = None
        self._max_normal_vadj_upper = 0.0
        self._prompt_prefix_text = ""

        self.prompt_state = prompt_state.PromptStateTracker()
        self.suggest_engine = suggestions.SuggestionEngine()

        self.get_style_context().add_class("nfua-pane-idle")

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.vte = Vte.Terminal()
        self.vte.set_hexpand(True)
        self.vte.set_vexpand(True)
        self.vte.set_allow_hyperlink(True)
        self.vte.set_scroll_on_output(False)
        self.vte.set_scroll_on_keystroke(True)
        self.vte.set_mouse_autohide(True)

        self.overlay = Gtk.Overlay()
        self.overlay.set_hexpand(True)
        self.overlay.set_vexpand(True)
        self.overlay.add(self.vte)

        self.ghost_label = suggest_overlay.GhostTextLabel()
        self.overlay.add_overlay(self.ghost_label)
        self.overlay.set_overlay_pass_through(self.ghost_label, True)

        self.suggest_popup = suggest_overlay.SuggestionPopup(on_pick=self._apply_suggestion)
        self.overlay.add_overlay(self.suggest_popup)
        self.overlay.set_overlay_pass_through(self.suggest_popup, False)
        self.overlay.connect("get-child-position", self._on_overlay_child_position)

        vadj = self.vte.get_vadjustment()
        self.scrollbar = Gtk.Scrollbar.new(Gtk.Orientation.VERTICAL, vadj)

        row.pack_start(self.overlay, True, True, 0)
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
        try:
            self.vte.connect("termprop-changed", self._on_termprop_changed)
        except TypeError:
            pass
        self.vte.connect("contents-changed", self._on_terminal_activity)
        self.vte.connect("cursor-moved", self._on_terminal_activity)
        vadj = self.vte.get_vadjustment()
        if vadj is not None:
            vadj.connect("value-changed", self._on_vadj_changed)
            vadj.connect("changed", self._on_vadj_changed)
        self.connect("destroy", self._on_pane_destroy)

    def _on_pane_destroy(self, *_args):
        if self._refresh_timer_id:
            try:
                GLib.source_remove(self._refresh_timer_id)
            except Exception:
                pass
            self._refresh_timer_id = 0

    def _on_focus_in(self, *_args):
        self._has_focus = True
        ctx = self.get_style_context()
        ctx.remove_class("nfua-pane-idle")
        ctx.add_class("nfua-pane-focused")
        cb = self.callbacks.get("on_focus")
        if cb:
            cb(self)
        self._schedule_suggestion_refresh()
        return False

    def _on_focus_out(self, *_args):
        self._has_focus = False
        ctx = self.get_style_context()
        ctx.remove_class("nfua-pane-focused")
        ctx.add_class("nfua-pane-idle")
        self.hide_suggestions()
        return False

    def _notify_title(self):
        cb = self.callbacks.get("on_title")
        if cb:
            cb(self)

    def spawn(self, cwd=None, argv=None):
        """Spawn the shell or command asynchronously via Vte.Terminal.spawn_async."""
        home = os.path.expanduser("~")
        work_dir = cwd if (cwd and os.path.isdir(cwd) and os.access(cwd, os.X_OK)) else home
        cmd = shell_init.build_shell_argv(default_shell(), explicit_argv=argv)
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
        self.hide_suggestions()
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

    # ---- OSC 133 prompt tracking & local IDE-style command suggestions
    def _pty_fd(self):
        pty = self.vte.get_pty()
        if pty is None:
            return None
        try:
            return pty.get_fd()
        except Exception:
            return None

    def _is_scrolled_up(self):
        vadj = self.vte.get_vadjustment()
        if vadj is None:
            return False
        upper = float(vadj.get_upper())
        page = float(vadj.get_page_size())
        val = float(vadj.get_value())
        return (upper - page - val) > 0.5

    def _detect_alt_screen_live(self, cur_row=None):
        """Detect live alternate-screen buffer independently of `in_prompt` (e.g. `fzf` / `bind -x` / CSI ?1049h)."""
        vadj = self.vte.get_vadjustment()
        if vadj is not None:
            upper = float(vadj.get_upper())
            page = float(vadj.get_page_size())
            if upper > page + 1.0:
                if upper > self._max_normal_vadj_upper:
                    self._max_normal_vadj_upper = upper
            elif self._max_normal_vadj_upper > page + 1.0:
                # Scrollback collapsed back to viewport height -> alternate screen active
                return True
            if cur_row is not None and upper > 0 and cur_row >= int(upper):
                # VTE alternate-screen ring coordinates jump beyond normal vadjustment upper
                return True

        # Prompt-prefix anchor: if the normal prompt prefix at prompt_end_pos disappeared
        # (blanked alt-screen on a fresh 1-line terminal or fullscreen TUI overwrite), suppress.
        if self._prompt_prefix_text.strip() and self.prompt_state.prompt_end_pos is not None:
            p_col, p_row = self.prompt_state.prompt_end_pos
            if p_col > 0:
                try:
                    cur_prefix = _unpack_vte_text(
                        self.vte.get_text_range_format(Vte.Format.TEXT, p_row, 0, p_row, p_col)
                    ).rstrip("\r\n")
                    if cur_prefix != self._prompt_prefix_text:
                        return True
                except Exception:
                    pass
        return False

    def _capture_prompt_prefix(self, pos):
        col, row = pos
        if col <= 0:
            self._prompt_prefix_text = ""
            return
        try:
            self._prompt_prefix_text = _unpack_vte_text(
                self.vte.get_text_range_format(Vte.Format.TEXT, row, 0, row, col)
            ).rstrip("\r\n")
        except Exception:
            self._prompt_prefix_text = ""

    def _on_termprop_changed(self, vte, name):
        cur_col, cur_row = vte.get_cursor_position()
        pos = (int(cur_col), int(cur_row))
        val = None
        if name == "vte.shell.precmd":
            # Reset scrollback baseline if a normal command such as `clear` reset the screen
            vadj = self.vte.get_vadjustment()
            if vadj is not None and float(vadj.get_upper()) <= float(vadj.get_page_size()) + 0.5:
                self._max_normal_vadj_upper = 0.0
            self._prompt_prefix_text = ""
        elif name == "vte.shell.postexec":
            try:
                val = _unpack_termprop_uint(vte.get_termprop_uint(name))
            except Exception:
                val = None
        elif name == "vte.shell.preexec":
            if self._last_input_text.strip() and not prompt_state.is_password_prompt_line(self._last_input_text):
                self.suggest_engine.record_session_command(self._last_input_text)

        if self.prompt_state.on_vte_termprop(name, value=val, cursor_pos=pos):
            self._dismissed_for_input = None
            if name == _TERMPROP_CMDSTART:
                self._capture_prompt_prefix(pos)
            if not self.prompt_state.in_prompt:
                self._last_input_text = ""
                self.hide_suggestions()
            else:
                self._schedule_suggestion_refresh()

    def _on_terminal_activity(self, *_args):
        if not self.cfg.get("suggestions", True):
            return
        if not self.prompt_state.in_prompt:
            if self.ghost_label.get_visible() or self.suggest_popup.get_visible():
                self.hide_suggestions()
            return
        self._schedule_suggestion_refresh()

    def _on_vadj_changed(self, *_args):
        if self._is_scrolled_up():
            self.hide_suggestions()
        elif self.prompt_state.in_prompt and self.cfg.get("suggestions", True):
            self._schedule_suggestion_refresh()
            self.overlay.queue_resize()

    def _schedule_suggestion_refresh(self):
        if self._refresh_timer_id:
            try:
                GLib.source_remove(self._refresh_timer_id)
            except Exception:
                pass
            self._refresh_timer_id = 0
        self._refresh_timer_id = GLib.timeout_add(15, self._on_refresh_timer)

    def _on_refresh_timer(self):
        self._refresh_timer_id = 0
        self.refresh_suggestions()
        return False

    def _read_current_input(self):
        """Return `(before_cursor, full_line, at_eol, cur_col, cur_row)` from VTE screen buffer."""
        cur_col, cur_row = self.vte.get_cursor_position()
        cur_col, cur_row = int(cur_col), int(cur_row)
        cols = max(1, int(self.vte.get_column_count()))
        try:
            full_line = _unpack_vte_text(
                self.vte.get_text_range_format(Vte.Format.TEXT, cur_row, 0, cur_row, cols)
            ).rstrip("\r\n")
        except Exception:
            full_line = ""

        p_end = self.prompt_state.prompt_end_pos
        if p_end is None:
            return "", full_line, False, cur_col, cur_row
        start_col, start_row = p_end
        if cur_row < start_row or (cur_row == start_row and cur_col < start_col):
            return "", full_line, False, cur_col, cur_row
        if cur_row - start_row > 4:
            return "", full_line, False, cur_col, cur_row

        try:
            if cur_row == start_row:
                if cur_col <= start_col:
                    before = ""
                else:
                    raw = _unpack_vte_text(
                        self.vte.get_text_range_format(Vte.Format.TEXT, start_row, start_col, cur_row, cur_col)
                    ).rstrip("\r\n")
                    span = cur_col - start_col
                    if all(ord(c) < 128 for c in raw) and len(raw) < span:
                        raw += " " * (span - len(raw))
                    before = raw
            else:
                parts = []
                first_part = _unpack_vte_text(
                    self.vte.get_text_range_format(Vte.Format.TEXT, start_row, start_col, start_row, cols)
                ).rstrip("\r\n")
                first_span = cols - start_col
                if all(ord(c) < 128 for c in first_part) and len(first_part) < first_span:
                    first_part += " " * (first_span - len(first_part))
                parts.append(first_part)
                for r in range(start_row + 1, cur_row):
                    mid = _unpack_vte_text(
                        self.vte.get_text_range_format(Vte.Format.TEXT, r, 0, r, cols)
                    ).rstrip("\r\n")
                    if all(ord(c) < 128 for c in mid) and len(mid) < cols:
                        mid += " " * (cols - len(mid))
                    parts.append(mid)
                if cur_col > 0:
                    last_part = _unpack_vte_text(
                        self.vte.get_text_range_format(Vte.Format.TEXT, cur_row, 0, cur_row, cur_col)
                    ).rstrip("\r\n")
                    if all(ord(c) < 128 for c in last_part) and len(last_part) < cur_col:
                        last_part += " " * (cur_col - len(last_part))
                    parts.append(last_part)
                before = "".join(parts)

            after = _unpack_vte_text(
                self.vte.get_text_range_format(Vte.Format.TEXT, cur_row, cur_col, cur_row, cols)
            ).strip()
        except Exception:
            return "", full_line, False, cur_col, cur_row

        return before, full_line, (after == ""), cur_col, cur_row

    def hide_suggestions(self):
        self._last_analysis = None
        self.ghost_label.clear_and_hide()
        self.suggest_popup.clear_and_hide()

    def dismiss_suggestions(self):
        """Hide suggestions for the current typed input until the user edits further."""
        self._dismissed_for_input = self._last_input_text
        self.hide_suggestions()

    def refresh_suggestions(self):
        """Evaluate safety gates + local suggestion engine and update ghost text & popup."""
        before, full_line, at_eol, cur_col, cur_row = self._read_current_input()
        self._last_input_text = before
        self._last_at_eol = at_eol
        self._last_cursor_pos = (cur_col, cur_row)

        reason = self.prompt_state.suppression_reason(
            enabled=bool(self.cfg.get("suggestions", True)),
            has_foreground_child=self.has_foreground_child(),
            pty_fd=self._pty_fd(),
            current_line=full_line,
            scrolled_up=self._is_scrolled_up(),
            focused=self._has_focus,
            alt_screen_override=self._detect_alt_screen_live(cur_row=cur_row),
        )
        if reason or not before.strip():
            self.hide_suggestions()
            return None

        if self._dismissed_for_input is not None:
            if before == self._dismissed_for_input:
                self.hide_suggestions()
                return None
            self._dismissed_for_input = None

        analysis = self.suggest_engine.analyze(before, cwd=self.current_dir(), max_items=6)
        self._last_analysis = analysis

        cols = max(1, int(self.vte.get_column_count()))
        avail_cols = max(0, cols - cur_col)
        if at_eol and analysis.ghost_suffix and avail_cols > 0:
            self.ghost_label.show_ghost(analysis.ghost_suffix, max_chars=avail_cols)
        else:
            self.ghost_label.clear_and_hide()

        self.suggest_popup.update(analysis)
        self.overlay.queue_resize()
        return analysis

    def accept_ghost_text(self):
        """Accept currently visible inline ghost text suffix at end-of-line."""
        if not (self.ghost_label.get_visible() and self.ghost_label.suffix and self._last_at_eol):
            return False
        suffix = self.ghost_label.suffix
        self.hide_suggestions()
        self.vte.feed_child(suffix.encode("utf-8"))
        self.vte.grab_focus()
        return True

    def _apply_suggestion(self, sug):
        """Apply a picked Suggestion onto the active shell command line cleanly."""
        if sug is None:
            return False
        before, _line, at_eol, _c, _r = self._read_current_input()
        if not at_eol:
            before = self._last_input_text
        payload = suggestions.compute_line_edit_bytes(before, sug.text)
        self.hide_suggestions()
        if payload:
            self.vte.feed_child(payload)
        self.vte.grab_focus()
        return True

    def _cursor_pixel_rect(self):
        cur_col, cur_row = self.vte.get_cursor_position()
        vadj = self.vte.get_vadjustment()
        v_val = float(vadj.get_value()) if vadj is not None else 0.0
        char_w = max(1, int(self.vte.get_char_width()))
        char_h = max(1, int(self.vte.get_char_height()))
        pad = self.vte.get_style_context().get_padding(Gtk.StateFlags.NORMAL)
        vis_row = max(0.0, float(cur_row) - v_val)
        x = int(pad.left + int(cur_col) * char_w)
        y = int(pad.top + vis_row * char_h)
        return x, y, char_w, char_h

    def _on_overlay_child_position(self, _overlay, widget, alloc):
        if not widget.get_visible():
            return False
        ov_alloc = self.overlay.get_allocation()
        ov_w = max(1, int(ov_alloc.width))
        ov_h = max(1, int(ov_alloc.height))
        cx, cy, _cw, ch = self._cursor_pixel_rect()

        if widget is self.ghost_label:
            _min_r, nat_r = widget.get_preferred_size()
            alloc.x = max(0, min(cx, ov_w - 1))
            alloc.y = max(0, min(cy, max(0, ov_h - ch)))
            alloc.width = max(1, min(int(nat_r.width), max(1, ov_w - alloc.x)))
            alloc.height = max(1, min(int(nat_r.height), ch + 2))
            return True

        if widget is self.suggest_popup:
            _min_r, nat_r = widget.get_preferred_size()
            max_pw = max(1, ov_w - 8)
            pw = min(max(min(240, max_pw), int(nat_r.width)), max_pw)
            ph = min(int(nat_r.height), max(80, ov_h - ch - 12))
            x = max(4, min(cx, max(4, ov_w - pw - 4)))
            below_y = cy + ch + 4
            if below_y + ph <= ov_h - 4:
                y = below_y
            else:
                y = max(4, cy - ph - 4)
            alloc.x = x
            alloc.y = y
            alloc.width = pw
            alloc.height = ph
            return True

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

        # Non-intrusive suggestion & inline ghost-text key handling (plain keys, no modifiers)
        if not ctrl and not alt and not shift:
            popup_vis = self.suggest_popup.get_visible()
            ghost_vis = self.ghost_label.get_visible()
            if kv == Gdk.KEY_Escape:
                if popup_vis or ghost_vis:
                    self.dismiss_suggestions()
                    return True
            elif kv == Gdk.KEY_Right:
                if ghost_vis and self._last_at_eol:
                    if self.accept_ghost_text():
                        return True
            elif kv == Gdk.KEY_Tab:
                if popup_vis and self.suggest_popup.suggestions:
                    chosen = self.suggest_popup.default_pick_suggestion()
                    if chosen is not None:
                        self._apply_suggestion(chosen)
                        return True
            elif kv == Gdk.KEY_Down:
                if popup_vis and self.suggest_popup.suggestions:
                    self.suggest_popup.move_selection(1)
                    return True
            elif kv == Gdk.KEY_Up:
                if popup_vis and self.suggest_popup.selected_index >= 0:
                    self.suggest_popup.move_selection(-1)
                    return True
                if popup_vis or ghost_vis:
                    self.hide_suggestions()
            elif kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                if popup_vis and self.suggest_popup.selected_index >= 0:
                    chosen = self.suggest_popup.selected_suggestion()
                    if chosen is not None:
                        self._apply_suggestion(chosen)
                        return True
                if popup_vis or ghost_vis:
                    self.hide_suggestions()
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
        if not self.cfg.get("suggestions", True):
            self.hide_suggestions()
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
        self.ghost_label.apply_font(desc)
        self.suggest_popup.apply_font(desc)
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
