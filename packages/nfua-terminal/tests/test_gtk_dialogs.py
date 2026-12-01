#!/usr/bin/env python3
"""Hidden Xvfb GTK3 dialog/CSS test (runs without Vte typelib)."""
import os
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_terminal import wire  # noqa: E402,F401

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from nfua_common.testing.check import Checks  # noqa: E402
from nfua_terminal import paste_guard, settings, theme_gtk  # noqa: E402
from nfua_terminal.ui import dialogs  # noqa: E402

t = Checks("gtk3 dialogs & theme")

# 1. CSS provider loads dark and light theme stylesheets cleanly
screen = Gdk.Screen.get_default()
t.ok(screen is not None, "Xvfb Gdk.Screen available")
for mode_name in ("dark", "light"):
    colors = theme_gtk.palette_colors(mode_name)
    css = theme_gtk.build_css(colors, ui_font_family="Liberation Sans", smooth=(mode_name == "light"))
    prov = Gtk.CssProvider()
    errs = []
    prov.connect("parsing-error", lambda _p, sec, err, e=errs: e.append((sec.get_start_line() + 1, err.message)))
    prov.load_from_data(css.encode("utf-8"))
    t.eq(errs, [], "%s CSS parses cleanly into Gtk.CssProvider" % mode_name)

# 2. CheatSheetPopover & PreferencesDialog construct & close cleanly
win = Gtk.Window(title="GTK Dialog Test Host")
win.set_default_size(640, 480)
btn = Gtk.Button(label="Anchor")
win.add(btn)
win.show_all()

pop = dialogs.CheatSheetPopover(relative_to=btn)
t.ok(isinstance(pop, Gtk.Popover), "CheatSheetPopover constructs")
pop.destroy()

pref = dialogs.PreferencesDialog(win, settings.DEFAULTS)
vals = pref.values()
t.eq(vals["mode"], "easy", "PreferencesDialog defaults to easy mode")
t.eq(vals["helper_bar"], False, "PreferencesDialog defaults helper_bar to False")
pref.destroy()

# 3. Safe paste dialog builds & cancels cleanly via main loop idle response
chk = paste_guard.inspect_paste("sudo rm -rf /tmp/test\necho second")
t.ok(chk.needs_confirm, "paste_guard flags dangerous multi-line paste")

# Drive confirm_paste_dialog with scheduled CANCEL response
def auto_cancel():
    for w in Gtk.Window.list_toplevels():
        if isinstance(w, Gtk.Dialog) and w.get_title() == "Confirm Paste (Easy Mode)":
            w.response(Gtk.ResponseType.CANCEL)
            return False
    return True

GLib.timeout_add(80, auto_cancel)
choice = dialogs.confirm_paste_dialog(win, chk)
t.eq(choice, "cancel", "confirm_paste_dialog defaults to cancel when cancelled")

# 4. AboutDialog builds 2-column Gtk.Grid shortcut table & show_about_dialog runs cleanly
about_dlg = dialogs.AboutDialog(win)
t.eq(about_dlg.title_text, "NFUA Terminal", "AboutDialog title_text")
t.ok(bool(about_dlg.version_text), "AboutDialog has version_text")
t.ok(len(about_dlg.features_list) >= 3, "AboutDialog has feature bullets")
t.ok(isinstance(about_dlg.shortcut_grid, Gtk.Grid), "AboutDialog builds Gtk.Grid shortcut table")
grid_keys = [about_dlg.shortcut_grid.get_child_at(0, r).get_text()
             for r in range(len(dialogs.TERMINAL_SHORTCUTS))]
t.eq(grid_keys, [k for k, _d in dialogs.TERMINAL_SHORTCUTS],
     "AboutDialog 2-column Gtk.Grid lists all verified shortcuts in order")
for expected_key in (
    "Ctrl+Shift+T",
    "Ctrl+Shift+W",
    "Ctrl+W",
    "Ctrl+Shift+O",
    "Ctrl+Shift+E",
    "Ctrl+Tab",
    "Ctrl+Page Up",
    "Ctrl+Page Down",
    "Ctrl+F / Ctrl+Shift+F",
    "Ctrl+Shift+C / Ctrl+Shift+V",
    "Ctrl+C / Ctrl+V",
    "Ctrl++ / Ctrl+- / Ctrl+0",
):
    t.ok(expected_key in grid_keys, "AboutDialog includes verified binding %s" % expected_key)
about_dlg.destroy()

about_seen = []


def auto_ok_about():
    for w in Gtk.Window.list_toplevels():
        if isinstance(w, dialogs.AboutDialog) and w.get_visible():
            about_seen.append(w.get_title())
            w.response(Gtk.ResponseType.OK)
            return False
    return True


GLib.timeout_add(80, auto_ok_about)
resp = dialogs.show_about_dialog(win)
t.eq(resp, Gtk.ResponseType.OK, "show_about_dialog returns OK on accept")
t.eq(about_seen, ["About NFUA Terminal"], "show_about_dialog opened with expected title")

win.destroy()
sys.exit(t.finish())
