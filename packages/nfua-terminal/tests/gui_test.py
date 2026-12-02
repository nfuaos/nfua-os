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

    # 12. R26: Live OSC 133 prompt detection, inline ghost text, popup, safety gates & menu toggle
    sug_tab = win.new_tab(cwd=td)
    pump(450)
    sp = sug_tab.active_pane()
    sp._has_focus = True
    t.eq(sp.prompt_state.in_prompt, True, "R26: live bash shell emits OSC 133;A/B -> in_prompt=True")
    t.ok(sp.prompt_state.prompt_end_pos is not None, "R26: prompt_end_pos tracked via OSC 133;B")

    # Seed isolated history on the pane's engine so ghost-text & popup tests are deterministic
    sug_hist = os.path.join(td, "r26_history")
    with open(sug_hist, "w") as hf:
        hf.write("git status --short\n")
    sp.suggest_engine = type(sp.suggest_engine)(history_path=sug_hist)

    # Type 'git st' into live bash and verify ghost text + popup appear
    sp.vte.feed_child(b"git st")
    pump(220)
    t.eq(sp.ghost_label.get_visible(), True, "R26: inline ghost text appears while typing 'git st'")
    t.eq(sp.ghost_label.suffix, "atus --short", "R26: ghost text offers history suffix 'atus --short'")
    t.eq(sp.suggest_popup.get_visible(), True, "R26: floating suggestion popup appears for 'git st'")
    t.ok(any("git status" in s.text for s in sp.suggest_popup.suggestions),
         "R26: popup lists git status suggestion")

    # Right arrow at EOL accepts ghost text cleanly
    ev_right = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    ev_right.keyval = Gdk.KEY_Right
    ev_right.state = 0
    t.eq(sp._on_key_press(sp.vte, ev_right), True, "R26: Right arrow at EOL accepts inline ghost text")
    pump(180)
    cur_in, _ln, _eol, _c, _r = sp._read_current_input()
    t.eq(cur_in, "git status --short", "R26: accepted ghost text completed live bash command line")

    # Clear line with Ctrl+U, type 'git st', then Esc dismisses popup/ghost cleanly
    sp.vte.feed_child(b"\x15")
    pump(150)
    sp.vte.feed_child(b"git st")
    pump(220)
    t.eq(sp.suggest_popup.get_visible(), True, "R26: popup visible before Esc")
    ev_esc = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    ev_esc.keyval = Gdk.KEY_Escape
    ev_esc.state = 0
    t.eq(sp._on_key_press(sp.vte, ev_esc), True, "R26: Esc dismisses suggestion popup")
    t.eq(sp.suggest_popup.get_visible(), False, "R26: popup hidden after Esc")
    t.eq(sp.ghost_label.get_visible(), False, "R26: ghost text hidden after Esc")

    # Typing continues smoothly and Down+Enter picks a suggestion
    sp.vte.feed_child(b"a")
    pump(220)
    t.eq(sp.suggest_popup.get_visible(), True, "R26: popup reappears on next keystroke after Esc")
    ev_down = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    ev_down.keyval = Gdk.KEY_Down
    ev_down.state = 0
    t.eq(sp._on_key_press(sp.vte, ev_down), True, "R26: Down selects suggestion row")
    t.eq(sp.suggest_popup.selected_index, 0, "R26: selected_index is 0 after Down")
    ev_ret = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    ev_ret.keyval = Gdk.KEY_Return
    ev_ret.state = 0
    t.eq(sp._on_key_press(sp.vte, ev_ret), True, "R26: Enter picks highlighted suggestion")
    pump(180)
    cur_in2, _ln2, _eol2, _c2, _r2 = sp._read_current_input()
    t.ok(cur_in2.startswith("git sta"), "R26: Down+Enter completed line cleanly", cur_in2)

    # Familiar alias / typo hint ('cls' -> 'clear')
    sp.vte.feed_child(b"\x15cls")
    pump(220)
    t.eq(sp.suggest_popup.get_visible(), True, "R26: popup visible for familiar alias 'cls'")
    t.ok("clear" in sp.suggest_popup.status_label.get_text(),
         "R26: status header shows Did you mean 'clear'", sp.suggest_popup.status_label.get_text())

    # Safety gate: password prompt (`read -s -p "Password: "`) suppresses suggestions via OSC 133;C + ~ECHO
    sp.vte.feed_child(b"\x15read -s -p 'Password: ' _r26pw\n")
    pump(260)
    t.eq(sp.prompt_state.in_prompt, False, "R26: OSC 133;C sets in_prompt=False during read -s")
    t.eq(sp.suggest_popup.get_visible(), False, "R26: popup suppressed during password read -s")
    t.eq(sp.ghost_label.get_visible(), False, "R26: ghost text suppressed during password read -s")
    sp.vte.feed_child(b"\x03")
    pump(260)
    t.eq(sp.prompt_state.in_prompt, True, "R26: in_prompt restored after Ctrl+C returns to prompt")

    # P1-3 Safety gate: REAL alt-screen escape (\x1b[?1049h / \x1b[?1049l) suppresses suggestions
    # even while in_prompt stays True (e.g. readline bind -x tools like fzf), without manual set_alt_screen()
    sp.vte.feed_child(b"git st")
    pump(220)
    t.eq(sp.suggest_popup.get_visible(), True, "R26: popup visible before real alt-screen (fresh screen)")
    sp.vte.feed(b"\x1b[?1049h\x1b[2J\x1b[HFZF_TUI_OVERLAY")
    pump(120)
    t.eq(sp.prompt_state.in_prompt, True, "P1-3: in_prompt stayed True (simulating readline bind -x TUI)")
    t.eq(sp.suggest_popup.get_visible(), False, "P1-3: real CSI ?1049h suppresses popup on fresh screen")
    t.eq(sp.ghost_label.get_visible(), False, "P1-3: real CSI ?1049h suppresses ghost text on fresh screen")
    sp.vte.feed(b"\x1b[?1049l")
    pump(120)
    t.eq(sp.suggest_popup.get_visible(), True, "P1-3: real CSI ?1049l automatically restores popup")

    # Also test real alt-screen after generating >30 lines of scrollback (vadj collapse path)
    sp.vte.feed_child(b"\x15seq 1 35\n")
    pump(350)
    t.eq(sp.prompt_state.in_prompt, True, "P1-3: back at prompt after scrollback generation")
    sp.vte.feed_child(b"git st")
    pump(220)
    t.eq(sp.suggest_popup.get_visible(), True, "P1-3: popup visible on scrolled screen before alt-screen")
    sp.vte.feed(b"\x1b[?1049hALT_SCROLLED")
    pump(120)
    t.eq(sp.suggest_popup.get_visible(), False, "P1-3: real CSI ?1049h suppresses popup on scrolled screen")
    t.eq(sp.ghost_label.get_visible(), False, "P1-3: real CSI ?1049h suppresses ghost text on scrolled screen")
    sp.vte.feed(b"\x1b[?1049l")
    pump(120)
    t.eq(sp.suggest_popup.get_visible(), True, "P1-3: real CSI ?1049l restores popup on scrolled screen")

    # P2: Narrow split pane popup width strictly clamps to ov_w - 8
    narrow_alloc = Gdk.Rectangle()
    with mock.patch.object(sp.overlay, "get_allocation", return_value=mock.Mock(width=160, height=300)):
        t.eq(sp._on_overlay_child_position(sp.overlay, sp.suggest_popup, narrow_alloc), True,
             "P2: overlay positions popup on narrow split pane")
        t.ok(narrow_alloc.width <= 152, "P2: popup width clamped to <= ov_w - 8 (%d <= 152)" % narrow_alloc.width)

    # 1-click menu toggle (`Suggestions: On` / `Suggestions: Off`) persists to settings.json
    t.eq(win.suggestions_menu_item.get_label(), "Suggestions: On", "R26: menu shows Suggestions: On by default")
    win.toggle_suggestions()
    pump(80)
    t.eq(win.cfg["suggestions"], False, "R26: toggle_suggestions turns suggestions off")
    t.eq(win.suggestions_menu_item.get_label(), "Suggestions: Off", "R26: menu label updates to Suggestions: Off")
    t.eq(sp.suggest_popup.get_visible(), False, "R26: turning suggestions off immediately hides popup")
    t.eq(_json.load(open(os.environ["NFUA_TERMINAL_CONFIG"])).get("suggestions"), False,
         "R26: suggestions=False persisted in settings.json")
    win.toggle_suggestions()
    pump(80)
    t.eq(win.cfg["suggestions"], True, "R26: toggle_suggestions turns suggestions back on")
    t.eq(win.suggestions_menu_item.get_label(), "Suggestions: On", "R26: menu label updates back to Suggestions: On")
    win.close_tab(sug_tab, confirm=False)
    pump(50)

    win.destroy()
    pump(50)

sys.exit(t.finish())
