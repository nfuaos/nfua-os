"""Non-focus-stealing GTK3 overlay widgets for inline ghost text and command suggestions."""
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gtk, Pango  # noqa: E402

_SOURCE_BADGE = {
    "history": "hist",
    "command": "cmd",
    "builtin": "sh",
    "subcommand": "sub",
    "path": "path",
    "typo": "fix",
}


class GhostTextLabel(Gtk.Label):
    """Dimmed inline ghost-text suffix overlaid at the terminal cursor."""

    def __init__(self):
        super().__init__(label="")
        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.START)
        self.set_xalign(0.0)
        self.set_yalign(0.0)
        self.set_can_focus(False)
        self.set_selectable(False)
        self.set_no_show_all(True)
        self.get_style_context().add_class("nfua-ghost-text")
        self._suffix = ""
        self.hide()

    @property
    def suffix(self):
        return self._suffix

    def apply_font(self, font_desc):
        if font_desc is not None:
            self.override_font(font_desc)

    def show_ghost(self, suffix, max_chars=80):
        clean = (suffix or "").splitlines()[0] if suffix else ""
        if not clean or max_chars <= 0:
            self.clear_and_hide()
            return
        self._suffix = clean
        shown = clean[:max_chars]
        self.set_text(shown)
        self.show()

    def clear_and_hide(self):
        self._suffix = ""
        self.set_text("")
        self.hide()


class SuggestionPopup(Gtk.Box):
    """Compact non-focus-stealing floating suggestion card rendered inside Gtk.Overlay."""

    def __init__(self, on_pick=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self._on_pick = on_pick
        self._suggestions = ()
        self._selected_index = -1
        self._row_widgets = []
        self._mono_desc = Pango.FontDescription("monospace 10")

        self.set_can_focus(False)
        self.set_no_show_all(True)
        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.START)
        self.get_style_context().add_class("nfua-suggest-popup")

        # Status / valid / typo hint header
        self.header_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.header_box.set_can_focus(False)
        self.header_box.get_style_context().add_class("nfua-suggest-header")

        self.status_dot = Gtk.Label(label="●")
        self.status_dot.set_can_focus(False)
        self.status_label = Gtk.Label(label="")
        self.status_label.set_xalign(0.0)
        self.status_label.set_can_focus(False)
        self.status_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.status_label.set_max_width_chars(56)

        self.header_box.pack_start(self.status_dot, False, False, 0)
        self.header_box.pack_start(self.status_label, True, True, 0)
        self.pack_start(self.header_box, False, False, 0)

        # Ranked suggestion rows container
        self.rows_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        self.rows_box.set_can_focus(False)
        self.pack_start(self.rows_box, False, False, 0)

        # Compact keybind footer
        self.footer_label = Gtk.Label(label="→ accept · Tab pick · ↓↑ select · Esc hide")
        self.footer_label.set_xalign(0.0)
        self.footer_label.set_can_focus(False)
        self.footer_label.get_style_context().add_class("nfua-suggest-footer")
        self.pack_start(self.footer_label, False, False, 0)

        self.hide()

    @property
    def suggestions(self):
        return self._suggestions

    @property
    def selected_index(self):
        return self._selected_index

    def apply_font(self, mono_desc):
        if mono_desc is not None:
            self._mono_desc = mono_desc.copy()
            # Slightly more compact monospace inside popup rows
            sz = self._mono_desc.get_size()
            if sz > 0:
                self._mono_desc.set_size(max(8 * Pango.SCALE, sz - Pango.SCALE))

    def _clear_rows(self):
        for child in list(self.rows_box.get_children()):
            self.rows_box.remove(child)
            child.destroy()
        self._row_widgets = []

    def _set_status_style(self, status):
        for w in (self.status_dot, self.status_label):
            ctx = w.get_style_context()
            ctx.remove_class("nfua-suggest-status-valid")
            ctx.remove_class("nfua-suggest-status-typo")
            ctx.remove_class("nfua-suggest-status-unknown")
            if status == "valid":
                ctx.add_class("nfua-suggest-status-valid")
            elif status == "typo":
                ctx.add_class("nfua-suggest-status-typo")
            elif status == "unknown":
                ctx.add_class("nfua-suggest-status-unknown")

    def update(self, analysis):
        """Render ANALYSIS into the popup; hide cleanly when nothing helpful to show."""
        if analysis is None or analysis.command_status == "empty":
            self.clear_and_hide()
            return
        has_rows = bool(analysis.suggestions)
        show_status = analysis.command_status in ("typo", "unknown") or (
            bool(analysis.status_hint) and has_rows
        )
        if not has_rows and not show_status:
            self.clear_and_hide()
            return

        self._suggestions = tuple(analysis.suggestions)
        self._selected_index = -1
        self._clear_rows()

        if show_status and analysis.status_hint:
            self._set_status_style(analysis.command_status)
            self.status_dot.set_text("●" if analysis.command_status == "valid" else "▲")
            self.status_label.set_text(analysis.status_hint)
            self.header_box.show_all()
        else:
            self.header_box.hide()

        for idx, sug in enumerate(self._suggestions):
            eb = Gtk.EventBox()
            eb.set_can_focus(False)
            eb.get_style_context().add_class("nfua-suggest-row")
            eb.connect("button-press-event", self._on_row_press, idx)

            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.set_can_focus(False)

            cmd_lbl = Gtk.Label(label=sug.display)
            cmd_lbl.set_xalign(0.0)
            cmd_lbl.set_can_focus(False)
            cmd_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            cmd_lbl.set_max_width_chars(30)
            cmd_lbl.override_font(self._mono_desc)
            cmd_lbl.get_style_context().add_class("nfua-suggest-cmd")

            badge_text = _SOURCE_BADGE.get(sug.source, sug.source[:4])
            badge_lbl = Gtk.Label(label=badge_text)
            badge_lbl.set_can_focus(False)
            badge_lbl.set_valign(Gtk.Align.CENTER)
            badge_lbl.get_style_context().add_class("nfua-suggest-badge")

            desc_lbl = Gtk.Label(label=sug.description)
            desc_lbl.set_xalign(0.0)
            desc_lbl.set_can_focus(False)
            desc_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            desc_lbl.set_max_width_chars(38)
            desc_lbl.get_style_context().add_class("nfua-suggest-desc")

            row.pack_start(cmd_lbl, False, False, 0)
            row.pack_start(badge_lbl, False, False, 0)
            row.pack_start(desc_lbl, True, True, 0)
            eb.add(row)
            eb.show_all()
            self.rows_box.pack_start(eb, False, False, 0)
            self._row_widgets.append(eb)

        if has_rows:
            self.rows_box.show()
            self.footer_label.show()
        else:
            self.rows_box.hide()
            self.footer_label.hide()

        self.show()

    def _on_row_press(self, _widget, event, idx):
        if event.button != 1:
            return False
        if 0 <= idx < len(self._suggestions) and self._on_pick:
            self._on_pick(self._suggestions[idx])
        return True

    def _refresh_selection_css(self):
        for i, w in enumerate(self._row_widgets):
            ctx = w.get_style_context()
            if i == self._selected_index:
                ctx.add_class("nfua-suggest-row-selected")
            else:
                ctx.remove_class("nfua-suggest-row-selected")

    def move_selection(self, delta):
        """Move selection by DELTA (+1 down, -1 up). Returns new selected_index."""
        n = len(self._suggestions)
        if n == 0:
            self._selected_index = -1
            return -1
        if self._selected_index < 0:
            self._selected_index = 0 if delta > 0 else (n - 1)
        else:
            nxt = self._selected_index + delta
            if nxt < 0:
                self._selected_index = -1
            elif nxt >= n:
                self._selected_index = 0
            else:
                self._selected_index = nxt
        self._refresh_selection_css()
        return self._selected_index

    def selected_suggestion(self):
        if 0 <= self._selected_index < len(self._suggestions):
            return self._suggestions[self._selected_index]
        return None

    def default_pick_suggestion(self):
        if 0 <= self._selected_index < len(self._suggestions):
            return self._suggestions[self._selected_index]
        if self._suggestions:
            return self._suggestions[0]
        return None

    def clear_and_hide(self):
        self._suggestions = ()
        self._selected_index = -1
        self._clear_rows()
        self.header_box.hide()
        self.rows_box.hide()
        self.footer_label.hide()
        self.hide()
