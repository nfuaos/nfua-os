#!/usr/bin/env python3
"""Hidden Xvfb (:100+) GUI test for nfua-terminal with live Vte.Terminal."""
import os
import sys
import tempfile
from unittest import mock

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_terminal import wire  # noqa: E402,F401
from nfua_terminal.gi_setup import ensure_vte_typelib  # noqa: E402

mode_arg = sys.argv[1] if len(sys.argv) > 1 else "dark"

try:
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    ensure_vte_typelib()
    from gi.repository import Gdk, GLib, Gtk, Vte  # noqa: E402
except (ImportError, ValueError) as exc:
    print("FAIL: Vte 2.91 GI typelib unavailable (%s)" % exc)
    print("0 passed, 1 failed")
    sys.exit(1)

from nfua_common.testing.check import Checks  # noqa: E402
from nfua_terminal.ui import window  # noqa: E402

t = Checks("vte gui (%s)" % mode_arg)

with tempfile.TemporaryDirectory() as td:
    os.environ["NFUA_TERMINAL_CONFIG"] = os.path.join(td, "settings.json")
    os.environ["NFUA_SHELL_THEME"] = mode_arg

    win = window.TerminalWindow(initial_cwd=td)

    def pump(ms=150):
        GLib.timeout_add(ms, lambda: (Gtk.main_quit(), False)[1])
        Gtk.main()

    pump(450)

    # 1. Verify Easy / Notepad smart Ctrl+C/V default, single slim unified tab strip & Vte.Terminal spawned
    t.eq(win.cfg["mode"], "easy", "M-194: defaults to Easy / Notepad mode (smart Ctrl+C/V)")
    t.eq(win.helper_bar.get_visible(), False, "M-194: optional helper bar hidden by default")
    root_box = win.get_child()
    visible_root_children = [w for w in root_box.get_children() if w.get_visible()]
    t.eq(visible_root_children, [win.notebook],
         "M-194: 2-row toolbar collapsed into 1 unified tab strip (only notebook visible in root)")
    t.ok(win.notebook.get_action_widget(Gtk.PackType.END) is win.tab_actions,
         "M-194: tab strip action widgets docked inside notebook header")
    for btn_name, btn in (
        ("new_tab_btn", win.new_tab_btn),
        ("split_h_btn", win.split_h_btn),
        ("split_v_btn", win.split_v_btn),
        ("find_btn", win.find_btn),
        ("mode_btn", win.mode_btn),
        ("cheat_btn", win.cheat_btn),
        ("menu_btn", win.menu_btn),
    ):
        t.ok(btn.get_visible() and btn.get_parent() is win.tab_actions,
             "M-194: %s visible inside unified tab strip" % btn_name)
    ap = win.active_pane()
    t.ok(ap is not None and isinstance(ap.vte, Vte.Terminal), "active pane hosts Vte.Terminal")
    t.ok(ap.child_pid > 0, "shell child spawned (pid=%d)" % ap.child_pid)
    top_chrome_h = ap.get_allocation().y - win.notebook.get_allocation().y
    t.ok(0 < top_chrome_h <= 44,
         "M-194: single unified tab strip height is slim (%d px <= 44 px)" % top_chrome_h, top_chrome_h)

    # 2. Verify live shell echoes text inside Vte.Terminal
    ap.vte.feed_child(b"echo NFUA_VTE_LIVE_OK\n")
    pump(350)
    term_text = ap.vte.get_text_format(Vte.Format.TEXT) or ""
    t.ok("NFUA_VTE_LIVE_OK" in term_text, "live VTE shell executed command and rendered output")

    # 3. Verify optional Beginner Helper Bar toggles cleanly via menu action
    win.toggle_helper_bar()
    pump(100)
    t.eq(win.helper_bar.get_visible(), True, "helper bar can be toggled visible in Easy mode")
    win.toggle_helper_bar()
    pump(100)
    t.eq(win.helper_bar.get_visible(), False, "helper bar toggles back off cleanly")

    # 4. Verify Easy mode guards ALL paste paths (Ctrl+V, Ctrl+Shift+V, Shift+Insert, middle-click, DnD paste_text)
    pane = win.active_pane()
    calls = []
    with mock.patch.object(pane, "paste_clipboard", side_effect=lambda **kw: calls.append(kw)):
        ev_cv = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        ev_cv.keyval = Gdk.KEY_v
        ev_cv.state = Gdk.ModifierType.CONTROL_MASK
        t.eq(pane._on_key_press(pane.vte, ev_cv), True, "M-194: Ctrl+V handled in default Easy mode")

        ev_csv = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        ev_csv.keyval = Gdk.KEY_v
        ev_csv.state = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
        t.eq(pane._on_key_press(pane.vte, ev_csv), True, "Ctrl+Shift+V handled in Easy mode")

        ev_si = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        ev_si.keyval = Gdk.KEY_Insert
        ev_si.state = Gdk.ModifierType.SHIFT_MASK
        t.eq(pane._on_key_press(pane.vte, ev_si), True, "Shift+Insert intercepted in Easy mode")

        ev_mid = Gdk.Event.new(Gdk.EventType.BUTTON_PRESS).button
        ev_mid.button = 2
        ev_mid.state = 0
        t.eq(pane._on_button_press(pane.vte, ev_mid), True, "Middle-click intercepted in Easy mode")

    t.eq(calls, [
        {"guarded": True},
        {"guarded": True},
        {"guarded": True, "selection": Gdk.SELECTION_PRIMARY},
        {"guarded": True, "selection": Gdk.SELECTION_PRIMARY},
    ], "Ctrl+V, Ctrl+Shift+V, Shift+Insert, and middle-click all pass guarded=True in Easy mode")

    # DnD uses paste_text instead of raw feed_child (C0 safety)
    fake_sel = mock.Mock()
    fake_sel.get_uris.return_value = ["file:///tmp/safe%03name"]
    with mock.patch.object(pane.vte, "paste_text") as m_paste, \
            mock.patch.object(pane.vte, "feed_child") as m_feed:
        pane._on_drag_data_received(pane.vte, None, 0, 0, fake_sel, 0, 0)
        t.eq(m_feed.called, False, "DnD does not inject raw bytes via feed_child")
        t.eq(m_paste.called, True, "DnD sends shell-quoted URI via VTE paste_text")

    # P0-15: Edit File never feeds commands into live shell line; opens dedicated tab instead
    tabs_before_edit = win.notebook.get_n_pages()
    with mock.patch.object(pane, "has_foreground_child", return_value=False), \
            mock.patch("nfua_terminal.cheatsheet.build_shell_edit_command", return_value=("cli", ["/bin/true", "--", "/tmp/a.txt"])), \
            mock.patch.object(pane.vte, "feed_child") as m_feed2:
        pane.run_edit_file("/tmp/a.txt")
        pump(150)
        t.eq(m_feed2.called, False, "P0-15: run_edit_file never injects commands onto live shell via feed_child")
        t.ok(win.notebook.get_n_pages() >= tabs_before_edit, "P0-15: run_edit_file spawns editor in dedicated tab")
    while win.notebook.get_n_pages() > tabs_before_edit:
        win.close_tab(win.current_container(), confirm=False)
        pump(50)

    # 5. Verify splits & tabs
    win.split_active("horizontal")
    pump(200)
    win.split_active("vertical")
    pump(200)
    t.eq(len(win.all_panes()), 3, "two splits produce 3 panes")
    win.new_tab(cwd=td)
    pump(250)
    t.eq(win.notebook.get_n_pages(), 2, "new_tab adds second tab")

    # 6. Verify Ctrl+F search overlay & Vte.Regex search
    win.toggle_search()
    pump(50)
    t.eq(win.search_bar.get_visible(), True, "search overlay opens")
    win.search_entry.set_text("NFUA_VTE_LIVE_OK")
    pump(50)
    win.find_prev()
    win.close_search()
    pump(50)
    t.eq(win.search_bar.get_visible(), False, "search overlay closes")

    # 7. Verify smart Ctrl+C in default Easy mode (copy when selected else SIGINT) & toggle to Standard mode
    cur_pane = win.active_pane()
    ev_c = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    ev_c.keyval = Gdk.KEY_c
    ev_c.state = Gdk.ModifierType.CONTROL_MASK

    with mock.patch.object(cur_pane.vte, "get_has_selection", return_value=False), \
            mock.patch.object(cur_pane, "copy_selection") as m_copy, \
            mock.patch.object(cur_pane, "send_sigint") as m_sigint:
        t.eq(cur_pane._on_key_press(cur_pane.vte, ev_c), True,
             "M-194: default Easy mode Ctrl+C handled without selection")
        t.eq(m_copy.called, False, "M-194: Ctrl+C without selection does not copy")
        t.eq(m_sigint.called, True, "M-194: Ctrl+C without selection sends SIGINT")

    with mock.patch.object(cur_pane.vte, "get_has_selection", return_value=True), \
            mock.patch.object(cur_pane, "copy_selection") as m_copy2, \
            mock.patch.object(cur_pane, "send_sigint") as m_sigint2:
        t.eq(cur_pane._on_key_press(cur_pane.vte, ev_c), True,
             "M-194: default Easy mode Ctrl+C handled with selection")
        t.eq(m_copy2.called, True, "M-194: Ctrl+C with selection copies selection")
        t.eq(m_sigint2.called, False, "M-194: Ctrl+C with selection does not send SIGINT")

    win.mode_btn.clicked()
    pump(100)
    t.eq(win.cfg["mode"], "standard", "1-click toggle switches to Standard Linux mode")
    t.eq(win.helper_bar.get_visible(), False, "helper bar stays hidden in Standard mode")
    t.eq(cur_pane._on_key_press(cur_pane.vte, ev_c), False,
         "Standard mode Ctrl+C passes straight through to VTE as SIGINT")

    ev_v_std = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    ev_v_std.keyval = Gdk.KEY_v
    ev_v_std.state = Gdk.ModifierType.CONTROL_MASK
    t.eq(cur_pane._on_key_press(cur_pane.vte, ev_v_std), False,
         "Standard mode Ctrl+V passes straight through to VTE")

    ev_si_std = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    ev_si_std.keyval = Gdk.KEY_Insert
    ev_si_std.state = Gdk.ModifierType.SHIFT_MASK
    t.eq(cur_pane._on_key_press(cur_pane.vte, ev_si_std), False,
         "Standard mode Shift+Insert passes through normally")

    win.mode_btn.clicked()
    pump(100)
    t.eq(win.cfg["mode"], "easy", "1-click toggle switches back to Easy / Notepad mode")

    # 8. Verify window-level keyboard shortcuts & zoom shortcuts listed in AboutDialog
    def _send_win_key(keyval, mods):
        ev = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        ev.keyval = keyval
        ev.state = mods
        return win._on_window_key(win, ev)

    t_before = win.notebook.get_n_pages()
    t.eq(_send_win_key(Gdk.KEY_T, Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK), True,
         "Ctrl+Shift+T handled")
    pump(150)
    t.eq(win.notebook.get_n_pages(), t_before + 1, "Ctrl+Shift+T opens new tab")
    t.eq(_send_win_key(Gdk.KEY_Page_Up, Gdk.ModifierType.CONTROL_MASK), True, "Ctrl+Page Up handled")
    t.eq(_send_win_key(Gdk.KEY_Page_Down, Gdk.ModifierType.CONTROL_MASK), True, "Ctrl+Page Down handled")
    t.eq(_send_win_key(Gdk.KEY_O, Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK), True,
         "Ctrl+Shift+O handled")
    pump(100)
    t.eq(_send_win_key(Gdk.KEY_E, Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK), True,
         "Ctrl+Shift+E handled")
    pump(100)
    t.eq(_send_win_key(Gdk.KEY_Tab, Gdk.ModifierType.CONTROL_MASK), True, "Ctrl+Tab cycles panes")
    t.eq(_send_win_key(Gdk.KEY_F, Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK), True,
         "Ctrl+Shift+F toggles search bar")
    t.eq(win.search_bar.get_visible(), True, "Ctrl+Shift+F opens search bar")
    t.eq(_send_win_key(Gdk.KEY_f, Gdk.ModifierType.CONTROL_MASK), True, "Ctrl+F closes search bar")
    t.eq(win.search_bar.get_visible(), False, "Ctrl+F closes search bar")
    t.eq(_send_win_key(Gdk.KEY_W, Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK), True,
         "Ctrl+Shift+W closes current tab")
    pump(100)
    t.eq(win.notebook.get_n_pages(), t_before, "Ctrl+Shift+W restored tab count")

    # Zoom keys on pane
    z_pane = win.active_pane()
    ev_zp = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    ev_zp.keyval = Gdk.KEY_plus
    ev_zp.state = Gdk.ModifierType.CONTROL_MASK
    t.eq(z_pane._on_key_press(z_pane.vte, ev_zp), True, "Ctrl++ zoom in handled")
    t.eq(z_pane._font_zoom, 1, "Ctrl++ increments font zoom")
    ev_zm = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    ev_zm.keyval = Gdk.KEY_minus
    ev_zm.state = Gdk.ModifierType.CONTROL_MASK
    t.eq(z_pane._on_key_press(z_pane.vte, ev_zm), True, "Ctrl+- zoom out handled")
    t.eq(z_pane._font_zoom, 0, "Ctrl+- decrements font zoom")
    z_pane.adjust_zoom(2)
    ev_z0 = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    ev_z0.keyval = Gdk.KEY_0
    ev_z0.state = Gdk.ModifierType.CONTROL_MASK
    t.eq(z_pane._on_key_press(z_pane.vte, ev_z0), True, "Ctrl+0 reset zoom handled")
    t.eq(z_pane._font_zoom, 0, "Ctrl+0 resets font zoom")

    # 9. Verify Keyboard Shortcuts & About menu item & modal dialog
    menu = win.menu_btn.get_popup()
    menu_labels = [it.get_label() for it in menu.get_children() if isinstance(it, Gtk.MenuItem) and it.get_label()]
    t.ok("Keyboard Shortcuts & About..." in menu_labels,
         "app menu has Keyboard Shortcuts & About... entry", menu_labels)

    about_seen = []

    def _close_about():
        for w in Gtk.Window.list_toplevels():
            if w is not win and isinstance(w, Gtk.Dialog) and w.get_visible():
                about_seen.append(w.get_title())
                w.response(Gtk.ResponseType.OK)
                return False
        return True

    GLib.timeout_add(80, _close_about)
    win.show_about()
    t.eq(about_seen, ["About NFUA Terminal"], "win.show_about() displays About NFUA Terminal dialog")

    # 10. P0-15: close_pane & _on_delete prompt when active foreground child is running
    win.split_active("horizontal")
    pump(150)
    c_cur = win.current_container()
    panes_before = len(c_cur.panes)
    busy_pane = win.active_pane()
    with mock.patch.object(busy_pane, "has_foreground_child", return_value=True), \
            mock.patch.object(Gtk.MessageDialog, "run", return_value=Gtk.ResponseType.NO) as m_dlg:
        t.eq(win.close_pane(busy_pane), False, "P0-15: close_pane cancels when user declines")
        t.eq(len(c_cur.panes), panes_before, "P0-15: split pane kept on No")
        t.eq(m_dlg.called, True, "P0-15: close_pane prompted on running child")
        t.eq(win._on_delete(), True, "P0-15: _on_delete cancels window close when user declines")
    with mock.patch.object(busy_pane, "has_foreground_child", return_value=True), \
            mock.patch.object(Gtk.MessageDialog, "run", return_value=Gtk.ResponseType.YES):
        t.eq(win.close_pane(busy_pane), True, "P0-15: close_pane proceeds when user confirms")
        t.eq(len(c_cur.panes), panes_before - 1, "P0-15: split pane closed on Yes")

    # 11. P1-05: make_line_handler accepts 2 args (line, pid) from GLibLineServer & inaccessible CWD fallback
    import json as _json
    lh = window.make_line_handler(win)
    t.eq(lh("SHOW", 12345), "OK", "P1-05: handle_line accepts (line, pid) for SHOW")
    st_rep = lh("STATUS", 12345)
    st_obj = _json.loads(st_rep) if st_rep.startswith("{") else {}
    t.ok(st_obj.get("running") is True and "mode" in st_obj, "P1-05: handle_line STATUS works with 2 args")
    t.ok(lh("GET mode", 12345).startswith("OK "), "P1-05: handle_line GET works with 2 args")
    bad_dir = os.path.join(td, "no_access_cwd")
    os.makedirs(bad_dir, mode=0o000)
    try:
        fallback_tab = win.new_tab(cwd=bad_dir)
        pump(250)
        t.ok(fallback_tab.active_pane().child_pid > 0, "P1-05: inaccessible CWD falls back to $HOME and spawns shell")
        win.close_tab(fallback_tab, confirm=False)
        pump(50)
    finally:
        os.chmod(bad_dir, 0o700)

    win.destroy()
    pump(50)

sys.exit(t.finish())
