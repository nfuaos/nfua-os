"""Dialogs and popovers for NFUA Terminal (Easy-mode paste guard, cheat sheet, preferences)."""
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Pango  # noqa: E402

from nfua_terminal import DISPLAY_NAME, VERSION, cheatsheet, paste_guard, settings  # noqa: E402

TERMINAL_SUMMARY = (
    "Native GTK3 and VTE terminal emulator for NFUA OS with tabbed sessions, "
    "split panes, and Easy / Standard modes."
)

TERMINAL_FEATURES = (
    "Split panes Left / Right and Top / Bottom, plus reorderable tabs",
    "Scrollback search (Find), clickable URLs and paths, and quoted drag-and-drop",
    "Local command suggestions, inline ghost-text completion, and typo hints",
    "Easy Mode smart Ctrl+C/V with safe-paste guard, optional Beginner Helper Bar, and Cheat Sheet",
    "Preferences, font customization, and live NFUA Dark / Light theme & 16-colour palette",
)

TERMINAL_SHORTCUTS = (
    ("Ctrl+Shift+T", "New tab"),
    ("Ctrl+Shift+W", "Close current tab"),
    ("Ctrl+W", "Close active pane (or tab if single)"),
    ("Ctrl+Shift+O", "Split pane Left / Right (horizontal)"),
    ("Ctrl+Shift+E", "Split pane Top / Bottom (vertical)"),
    ("Ctrl+Tab", "Cycle focus between split panes"),
    ("Ctrl+Page Up", "Switch to previous tab"),
    ("Ctrl+Page Down", "Switch to next tab"),
    ("Ctrl+F / Ctrl+Shift+F", "Toggle scrollback search bar"),
    ("Enter / Shift+Enter / Esc", "Next match, previous match, or close search bar"),
    ("Ctrl+Shift+C / Ctrl+Shift+V", "Copy selection / paste clipboard"),
    ("Ctrl+C / Ctrl+V", "Smart copy or interrupt / safe paste (Easy Mode)"),
    ("Shift+Insert", "Safe paste primary selection (Easy Mode)"),
    ("Right (→) / Tab / Esc", "Accept ghost text, pick suggestion, or hide popup"),
    ("Ctrl++ / Ctrl+- / Ctrl+0", "Zoom font in, zoom out, or reset zoom"),
    ("Ctrl+Click", "Open URL or local file path under pointer"),
)


def confirm_paste_dialog(parent, paste_check):
    """Show a modal confirmation dialog for multi-line or risky paste text in Easy mode.
    Returns 'paste', 'paste_single', or 'cancel'."""
    dlg = Gtk.Dialog(
        title="Confirm Paste (Easy Mode)",
        transient_for=parent,
        modal=True,
        destroy_with_parent=True,
    )
    dlg.get_style_context().add_class("nfua-dialog")
    dlg.set_default_size(520, 320)

    box = dlg.get_content_area()
    box.set_spacing(10)
    box.set_margin_top(14)
    box.set_margin_bottom(10)
    box.set_margin_start(14)
    box.set_margin_end(14)

    banner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    banner.get_style_context().add_class("nfua-warn-banner")
    title_lbl = Gtk.Label()
    title_lbl.set_markup("<b>Review text before pasting into the terminal</b>")
    title_lbl.set_xalign(0.0)
    banner.pack_start(title_lbl, False, False, 0)

    for reason in paste_check.reasons:
        rlbl = Gtk.Label(label="• " + reason)
        rlbl.set_xalign(0.0)
        rlbl.set_line_wrap(True)
        banner.pack_start(rlbl, False, False, 0)
    box.pack_start(banner, False, False, 0)

    preview_lbl = Gtk.Label(label="Exact text to send:")
    preview_lbl.set_xalign(0.0)
    box.pack_start(preview_lbl, False, False, 0)

    scrolled = Gtk.ScrolledWindow()
    scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
    scrolled.set_vexpand(True)
    scrolled.set_min_content_height(130)

    tv = Gtk.TextView()
    tv.set_editable(False)
    tv.set_cursor_visible(False)
    tv.set_monospace(True)
    tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
    tv.get_style_context().add_class("nfua-code-preview")
    tv.get_buffer().set_text(paste_check.preview)
    scrolled.add(tv)
    box.pack_start(scrolled, True, True, 0)

    dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
    stripped = paste_guard.strip_trailing_newlines(paste_check.text)
    single_line_possible = not paste_guard.has_line_separator(stripped)
    if single_line_possible and paste_guard.has_line_separator(paste_check.text):
        dlg.add_button("Paste Without Newline", 10)
    paste_btn = dlg.add_button("Paste Anyway", Gtk.ResponseType.ACCEPT)
    paste_btn.get_style_context().add_class("destructive-action")
    dlg.set_default_response(Gtk.ResponseType.CANCEL)

    dlg.show_all()
    resp = dlg.run()
    dlg.destroy()
    if resp == Gtk.ResponseType.ACCEPT:
        return "paste"
    if resp == 10:
        return "paste_single"
    return "cancel"


class CheatSheetPopover(Gtk.Popover):
    """Quick reference popover mapping classic commands to Linux equivalents."""

    def __init__(self, relative_to=None):
        super().__init__(relative_to=relative_to)
        self.set_position(Gtk.PositionType.BOTTOM)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        outer.set_margin_top(12)
        outer.set_margin_bottom(12)
        outer.set_margin_start(12)
        outer.set_margin_end(12)
        outer.set_size_request(480, 360)

        head = Gtk.Label()
        head.set_markup("<b>Command Quick Reference (Classic → Linux)</b>")
        head.set_xalign(0.0)
        outer.pack_start(head, False, False, 0)

        tip = Gtk.Label(
            label="Easy Mode tips: Ctrl+C copies when selected (else sends interrupt), "
                  "Ctrl+V safe-pastes, and `edit <file>` opens micro / Notepad."
        )
        tip.set_line_wrap(True)
        tip.set_xalign(0.0)
        outer.pack_start(tip, False, False, 0)

        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw.set_vexpand(True)

        grid = Gtk.Grid()
        grid.set_column_spacing(14)
        grid.set_row_spacing(5)

        for col, title in enumerate(("Classic", "Linux Command", "Description")):
            lbl = Gtk.Label()
            lbl.set_markup("<b>%s</b>" % title)
            lbl.set_xalign(0.0)
            grid.attach(lbl, col, 0, 1, 1)

        for row, (classic, linux_cmd, desc) in enumerate(cheatsheet.CLASSIC_TO_LINUX, start=1):
            c_lbl = Gtk.Label(label=classic)
            c_lbl.set_xalign(0.0)
            c_lbl.modify_font(Pango.FontDescription("monospace"))
            l_lbl = Gtk.Label(label=linux_cmd)
            l_lbl.set_xalign(0.0)
            l_lbl.set_selectable(True)
            l_lbl.modify_font(Pango.FontDescription("monospace"))
            d_lbl = Gtk.Label(label=desc)
            d_lbl.set_xalign(0.0)
            d_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            grid.attach(c_lbl, 0, row, 1, 1)
            grid.attach(l_lbl, 1, row, 1, 1)
            grid.attach(d_lbl, 2, row, 1, 1)

        sw.add(grid)
        outer.pack_start(sw, True, True, 0)
        outer.show_all()
        self.add(outer)


class PreferencesDialog(Gtk.Dialog):
    """Preferences editor for NFUA Terminal settings."""

    def __init__(self, parent, current_settings):
        super().__init__(
            title="Terminal Preferences",
            transient_for=parent,
            modal=True,
            destroy_with_parent=True,
        )
        self.get_style_context().add_class("nfua-dialog")
        self.set_default_size(440, -1)
        self._cfg = dict(current_settings)

        box = self.get_content_area()
        box.set_spacing(10)
        box.set_margin_top(14)
        box.set_margin_bottom(10)
        box.set_margin_start(14)
        box.set_margin_end(14)

        grid = Gtk.Grid()
        grid.set_column_spacing(12)
        grid.set_row_spacing(8)
        row = 0

        def add_row(label_text, widget):
            nonlocal row
            lbl = Gtk.Label(label=label_text)
            lbl.set_xalign(0.0)
            grid.attach(lbl, 0, row, 1, 1)
            grid.attach(widget, 1, row, 1, 1)
            row += 1

        self.mode_combo = Gtk.ComboBoxText()
        self.mode_combo.append("easy", "Easy / Notepad Mode (Default)")
        self.mode_combo.append("standard", "Standard Linux Mode")
        self.mode_combo.set_active_id(self._cfg.get("mode", "easy"))
        add_row("Input Mode:", self.mode_combo)

        self.theme_combo = Gtk.ComboBoxText()
        for k, label in (("follow", "Follow Shell"), ("dark", "Dark"), ("light", "Light")):
            self.theme_combo.append(k, label)
        self.theme_combo.set_active_id(self._cfg.get("theme", "follow"))
        add_row("Theme:", self.theme_combo)

        self.font_entry = Gtk.Entry()
        self.font_entry.get_style_context().add_class("nfua-entry")
        self.font_entry.set_text(str(self._cfg.get("font_family", "default")))
        add_row("Font Family:", self.font_entry)

        self.size_spin = Gtk.SpinButton.new_with_range(6, 48, 1)
        self.size_spin.set_value(int(self._cfg.get("font_size", 11)))
        add_row("Font Size (pt):", self.size_spin)

        self.scroll_spin = Gtk.SpinButton.new_with_range(100, 200000, 500)
        self.scroll_spin.set_value(int(self._cfg.get("scrollback_lines", 10000)))
        add_row("Scrollback Lines:", self.scroll_spin)

        self.cursor_combo = Gtk.ComboBoxText()
        for k, label in (("block", "Block"), ("ibeam", "I-Beam"), ("underline", "Underline")):
            self.cursor_combo.append(k, label)
        self.cursor_combo.set_active_id(self._cfg.get("cursor_shape", "block"))
        add_row("Cursor Shape:", self.cursor_combo)

        box.pack_start(grid, False, False, 0)

        self.blink_chk = Gtk.CheckButton(label="Blink cursor")
        self.blink_chk.set_active(bool(self._cfg.get("cursor_blink", True)))
        box.pack_start(self.blink_chk, False, False, 0)

        self.bell_chk = Gtk.CheckButton(label="Audible bell")
        self.bell_chk.set_active(bool(self._cfg.get("audible_bell", False)))
        box.pack_start(self.bell_chk, False, False, 0)

        self.helper_chk = Gtk.CheckButton(label="Show Beginner Helper Bar in Easy Mode")
        self.helper_chk.set_active(bool(self._cfg.get("helper_bar", False)))
        box.pack_start(self.helper_chk, False, False, 0)

        self.suggestions_chk = Gtk.CheckButton(label="Show local command suggestions & inline ghost text")
        self.suggestions_chk.set_active(bool(self._cfg.get("suggestions", True)))
        box.pack_start(self.suggestions_chk, False, False, 0)

        self.rclick_chk = Gtk.CheckButton(label="In Easy Mode, right-click pastes when nothing is selected")
        self.rclick_chk.set_active(bool(self._cfg.get("easy_right_click_paste", True)))
        box.pack_start(self.rclick_chk, False, False, 0)

        self.safe_paste_chk = Gtk.CheckButton(label="In Easy Mode, confirm multi-line or risky pastes")
        self.safe_paste_chk.set_active(bool(self._cfg.get("safe_paste_warn", True)))
        box.pack_start(self.safe_paste_chk, False, False, 0)

        self.confirm_close_chk = Gtk.CheckButton(label="Warn before closing a tab with a running process")
        self.confirm_close_chk.set_active(bool(self._cfg.get("confirm_close_running", True)))
        box.pack_start(self.confirm_close_chk, False, False, 0)

        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        ok_btn = self.add_button("Apply", Gtk.ResponseType.OK)
        ok_btn.get_style_context().add_class("suggested-action")
        self.set_default_response(Gtk.ResponseType.OK)
        self.show_all()

    def values(self):
        fam = self.font_entry.get_text().strip() or "default"
        return {
            "mode": self.mode_combo.get_active_id() or "easy",
            "theme": self.theme_combo.get_active_id() or "follow",
            "font_family": fam,
            "font_size": int(self.size_spin.get_value()),
            "scrollback_lines": int(self.scroll_spin.get_value()),
            "cursor_shape": self.cursor_combo.get_active_id() or "block",
            "cursor_blink": bool(self.blink_chk.get_active()),
            "audible_bell": bool(self.bell_chk.get_active()),
            "helper_bar": bool(self.helper_chk.get_active()),
            "suggestions": bool(self.suggestions_chk.get_active()),
            "easy_right_click_paste": bool(self.rclick_chk.get_active()),
            "safe_paste_warn": bool(self.safe_paste_chk.get_active()),
            "confirm_close_running": bool(self.confirm_close_chk.get_active()),
        }


class AboutDialog(Gtk.Dialog):
    """Keyboard Shortcuts & About dialog for NFUA Terminal."""

    def __init__(
        self,
        parent=None,
        title=DISPLAY_NAME,
        version=VERSION,
        summary=TERMINAL_SUMMARY,
        features=TERMINAL_FEATURES,
        shortcuts=TERMINAL_SHORTCUTS,
        icon_pixbuf=None,
    ):
        win_title = title if str(title).lower().startswith("about ") else ("About %s" % title)
        super().__init__(
            title=win_title,
            transient_for=parent,
            modal=True,
            destroy_with_parent=True,
        )
        self.title_text = str(title)
        self.version_text = str(version)
        self.summary_text = str(summary)
        self.features_list = tuple(features)
        self.shortcuts_list = tuple(shortcuts)

        self.get_style_context().add_class("nfua-dialog")
        self.set_default_size(540, 560)

        box = self.get_content_area()
        box.set_spacing(12)
        box.set_margin_top(16)
        box.set_margin_bottom(12)
        box.set_margin_start(18)
        box.set_margin_end(18)

        # Header: optional icon + title/version + summary
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        if icon_pixbuf is not None:
            img = Gtk.Image.new_from_pixbuf(icon_pixbuf)
            img.set_valign(Gtk.Align.START)
            header.pack_start(img, False, False, 0)

        head_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title_lbl = Gtk.Label(label=self.title_text)
        title_lbl.set_xalign(0.0)
        title_lbl.get_style_context().add_class("nfua-about-title")
        title_row.pack_start(title_lbl, False, False, 0)

        if self.version_text:
            ver_lbl = Gtk.Label(label=self.version_text)
            ver_lbl.set_valign(Gtk.Align.CENTER)
            ver_lbl.get_style_context().add_class("nfua-about-version")
            title_row.pack_start(ver_lbl, False, False, 0)
        head_text.pack_start(title_row, False, False, 0)

        if self.summary_text:
            sum_lbl = Gtk.Label(label=self.summary_text)
            sum_lbl.set_xalign(0.0)
            sum_lbl.set_line_wrap(True)
            sum_lbl.set_max_width_chars(56)
            head_text.pack_start(sum_lbl, False, False, 0)

        header.pack_start(head_text, True, True, 0)
        box.pack_start(header, False, False, 0)

        # Features bullet list
        if self.features_list:
            feat_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            for feat in self.features_list:
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                dot = Gtk.Label(label="•")
                dot.set_valign(Gtk.Align.START)
                dot.get_style_context().add_class("nfua-about-bullet")
                flbl = Gtk.Label(label=feat)
                flbl.set_xalign(0.0)
                flbl.set_line_wrap(True)
                flbl.set_max_width_chars(60)
                row.pack_start(dot, False, False, 0)
                row.pack_start(flbl, True, True, 0)
                feat_box.pack_start(row, False, False, 0)
            box.pack_start(feat_box, False, False, 0)

        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep.get_style_context().add_class("nfua-about-divider")
        box.pack_start(sep, False, False, 0)

        # 2-column Keyboard Shortcuts table
        sec_lbl = Gtk.Label(label="Keyboard Shortcuts")
        sec_lbl.set_xalign(0.0)
        sec_lbl.get_style_context().add_class("nfua-about-section")
        box.pack_start(sec_lbl, False, False, 0)

        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw.set_vexpand(True)
        sw.set_min_content_height(240)

        grid = Gtk.Grid()
        grid.set_column_spacing(14)
        grid.set_row_spacing(6)
        grid.set_margin_top(2)
        grid.set_margin_bottom(2)
        grid.set_margin_end(4)
        self.shortcut_grid = grid

        mono_desc = Pango.FontDescription("monospace")
        for row_idx, (keys_text, desc_text) in enumerate(self.shortcuts_list):
            cap = Gtk.Label(label=keys_text)
            cap.set_xalign(0.0)
            cap.set_halign(Gtk.Align.START)
            cap.set_valign(Gtk.Align.CENTER)
            cap.modify_font(mono_desc)
            cap.get_style_context().add_class("nfua-about-keycap")

            dlbl = Gtk.Label(label=desc_text)
            dlbl.set_xalign(0.0)
            dlbl.set_line_wrap(True)
            dlbl.set_hexpand(True)

            grid.attach(cap, 0, row_idx, 1, 1)
            grid.attach(dlbl, 1, row_idx, 1, 1)

        sw.add(grid)
        box.pack_start(sw, True, True, 0)

        self.ok_button = self.add_button("OK", Gtk.ResponseType.OK)
        self.ok_button.get_style_context().add_class("suggested-action")
        self.set_default_response(Gtk.ResponseType.OK)
        self.show_all()


def show_about_dialog(parent, icon_pixbuf=None):
    """Run the Keyboard Shortcuts & About dialog modally and return its response."""
    dlg = AboutDialog(parent=parent, icon_pixbuf=icon_pixbuf)
    resp = dlg.run()
    dlg.destroy()
    return resp
