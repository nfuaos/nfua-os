"""Every interface colour of the three Settings windows, in pairs (dark, light), and the ONE
restyle (contract: notes/theme-mode.md, key "apps").

    K["s_text"]                      the value in force, "#rrggbb"; read at paint time
    STYLE % K                        a style sheet from the table
    look.indicators()                the shared check boxes / radio buttons of the mode in force
    look.menus()                     popup menus (line-edit menus too) in the mode in force
    look.styled(widget, template)    widget.setStyleSheet(template % K) now and after a change
    look.start(app, sheet=…, palette=…)   follow the shell-wide file: an open window changes at once

K = the library's table of the mode (the classic System window and Mouse Properties are drawn
from it, as before) + the roles of the Settings window itself (`s_…`, below). Dark is the look
Settings always had; light is the light Settings look (white content, light grey
navigation, icons in the text colour). Picture colours (the app icons, the monitor, the mouse,
the folder, the NFUA logo, the preview on the Colours page) are content and stay.
"""
import weakref

import wire  # noqa: F401  (finds nfua-common)
from nfua_common import theme

PAIRS = {                                   # role: (dark, light)
    "s_bg": ("#000000", "#ffffff"),               # page
    "s_nav": ("#1f1f1f", "#f2f2f2"),              # left pane
    "s_hover": ("#2f2f2f", "#dadada"),            # row under the pointer
    "s_text": ("#ffffff", "#000000"),
    "s_dim": ("#a0a0a0", "#5c5c5c"),              # descriptions, "Stored in"
    "s_soft": ("#d0d0d0", "#333333"),             # second-rank text (drive lines, system format)
    "s_locked": ("#8a8a8a", "#6e6e6e"),           # On / Off beside a locked switch
    "s_accent": ("#0078d7", "#0078d7"),
    "s_link": ("#4ca6e8", "#0063b1"),             # links and the tile icons
    "s_link_hover": ("#a0a0a0", "#5c5c5c"),
    "s_err": ("#ff6b6b", "#c50f1f"),
    "s_ok": ("#6ccb5f", "#0f7b0f"),
    "s_warn": ("#ffb900", "#8a5a00"),             # amber: something to look at (input lag line)
    "s_control": ("#333333", "#cccccc"),          # button
    "s_button_hover": ("#858585", "#7a7a7a"),     # its border under the pointer
    "s_button_pressed": ("#666666", "#999999"),
    "s_disabled": ("#777777", "#7a7a7a"),         # disabled text and chevron
    "s_disabled_border": ("#444444", "#cccccc"),
    "s_field": ("#000000", "#ffffff"),            # drop-down, number and text boxes
    "s_field_border": ("#8a8a8a", "#7a7a7a"),
    "s_field_hover": ("#c8c8c8", "#1f1f1f"),
    "s_search": ("#1f1f1f", "#ffffff"),           # search box at rest
    "s_search_glyph": ("#c8c8c8", "#5c5c5c"),
    "s_sel": ("#0078d7", "#0067c0"),              # chosen row of a drop-down list (white text on it)
    "s_sel_text": ("#ffffff", "#ffffff"),
    "s_popup": ("#2b2b2b", "#f2f2f2"),            # drop-down list, search results
    "s_popup_border": ("#555555", "#c6c6c6"),
    "s_popup_hover": ("#454545", "#dadada"),
    "s_tip": ("#2b2b2b", "#f2f2f2"),
    "s_tip_text": ("#ffffff", "#000000"),
    "s_tip_border": ("#767676", "#767676"),
    "s_output": ("#111111", "#f7f7f7"),           # output of a job
    "s_output_border": ("#444444", "#c6c6c6"),
    "s_scroll": ("#171717", "#f0f0f0"),
    "s_scroll_handle": ("#4d4d4d", "#c2c2c2"),
    "s_scroll_hover": ("#7a7a7a", "#a6a6a6"),
    "s_tile_border": ("#6b6b6b", "#999999"),      # home tile under the pointer
    "s_switch_knob": ("#ffffff", "#ffffff"),      # knob on the accent colour
    "s_switch_dead_fill": ("#555555", "#cccccc"),  # a locked switch that is on
    "s_switch_dead_knob": ("#999999", "#ffffff"),
    "s_switch_dead": ("#666666", "#999999"),      # a locked switch that is off
    "s_groove": ("#a0a0a0", "#8a8a8a"),           # slider
    "s_handle_hover": ("#ffffff", "#1f1f1f"),
    "s_handle_focus": ("#4ca6e8", "#005a9e"),
    "s_handle_dead": ("#6d6d6d", "#a6a6a6"),
    "s_icon_off": ("#6d6d6d", "#8a8a8a"),         # network picture: not connected
    "s_bad": ("#e81123", "#e81123"),              # the cross, a full drive
    "s_bar_bg": ("#3b3b3b", "#e6e6e6"),           # drive bar
    "s_card": ("#1f1f1f", "#f2f2f2"),             # drive row under the pointer
    # the classic windows (library table) with roles of their own
    "c_err": ("#ff6b6b", "#c50f1f"),
    "c_page": ("#202020", "#ffffff"),             # the System window (a Control Panel page is white)
    # the classic Control Panel window (controlpanel.py), light palette for "All Control Panel Items"
    "cp_bg": ("#202020", "#ffffff"),
    "cp_bar": ("#191919", "#ffffff"),             # toolbar with the address bar
    "cp_bar_text": ("#ffffff", "#000000"),
    "cp_field": ("#191919", "#ffffff"),           # address and search boxes
    "cp_field_border": ("#535353", "#d9d9d9"),
    "cp_field_hover": ("#7a7a7a", "#7eb4ea"),
    "cp_menu": ("#2b2b2b", "#ffffff"),            # menu bar
    "cp_menu_line": ("#3c3c3c", "#ededed"),
    "cp_menu_hover": ("#414141", "#e5f3ff"),
    "cp_name": ("#7ed492", "#157a3c"),            # item names (green)
    "cp_heading": ("#8ab4ff", "#1e43ad"),         # "Adjust your computer's settings"
    "cp_link": ("#4cc2ff", "#1e64c8"),            # View by choice, task links
    "cp_dim": ("#a6a6a6", "#6d6d6d"),
    "cp_rule": ("#3c3c3c", "#deecf9"),            # the line under the heading (two tones)
    "cp_rule_soft": ("#2b2b2b", "#ecf4fb"),
    "cp_sel": ("#2d3b4a", "#e5f3ff"),             # the item with the keyboard focus
    "cp_sel_border": ("#4f6b8a", "#99d1ff"),
    "cp_glyph": ("#ffffff", "#000000"),           # toolbar arrows
    "cp_glyph_off": ("#6d6d6d", "#b0b0b0"),
}

K = {}                    # the table in force; filled in place, so `from look import K` stays valid
MODE = ["dark"]
_styled = []              # (weakref to widget, template or function)
_listeners = []           # functions called after a change (caches to drop)
_started = {}             # QApplication -> stop function


_FONTS = {}              # role -> family, resolved once per process
GENERIC_FONT = {"ui": "sans-serif", "mono": "monospace"}


def font(role="ui"):
    """The family of a font role through the shared library (nfua_common.fonts: ui, mono; the user's choice,
    else the desktop's, else a free default); the generic name when the library gives none. No family name is
    written in Settings' code (H-39): style sheets use %(font_ui)s / %(font_mono)s, make_app() font("ui")."""
    if role not in _FONTS:
        fam = ""
        try:
            from nfua_common import fonts
            fam = fonts.family(role)
        except Exception:                         # noqa: BLE001  (no library or no fontconfig: the generic name)
            fam = ""
        _FONTS[role] = (fam or GENERIC_FONT.get(role, "sans-serif")).replace("'", "")
    return _FONTS[role]


def table(mode):
    out = dict(theme.LIGHT if mode == "light" else theme.DARK)
    out.update({k: v[1 if mode == "light" else 0] for k, v in PAIRS.items()})
    out.update(font_ui=font("ui"), font_mono=font("mono"))
    return out


def use(mode):
    MODE[0] = "light" if mode == "light" else "dark"
    K.clear()
    K.update(table(MODE[0]))


use("dark")


def col(name):
    """A role's value, or the text itself when it is a plain colour."""
    return K.get(name, name)


def _sheet(source):
    return source() if callable(source) else source % K


def indicators():
    """The shell's check boxes and radio buttons in the mode in force (nfua-common 0.1.21, the
    accent form: accent fill + white tick, accent ring + dot, grey when disabled,
    13 logical px; Qt scales them, model A). They also cover item-view ticks
    (QAbstractItemView::indicator: the list editor's rows). The accent is the library's: the
    table K lays only the `s_…` roles over theme.DARK / theme.LIGHT."""
    from nfua_common.qt import marks
    m = theme.METRICS
    return theme.indicator_qss(K, m, **marks.for_sheet(K, m["indicator"]))


def menus():
    """Popup menus in the mode in force (the library's QMenu rules, theme.menu_qss): the edit menu of
    every line edit and spin box, combo and tool menus. Popups are windows of their own, so they get
    their look only from an application sheet or their parent's sheet. Menu text at 12 px."""
    return theme.menu_qss(K, theme.METRICS) + "QMenu { font-family:'%s'; font-size:12px; }\n" % font("ui")


def styled(widget, source):
    """Give the widget a style sheet built from the table (a `%(role)s` template, or a function
    returning the sheet); it is built again whenever the mode changes."""
    widget.setStyleSheet(_sheet(source))
    _styled.append((weakref.ref(widget), source))
    return widget


def on_restyle(fn):
    _listeners.append(fn)


def apply(mode, app=None, sheet=None, palette=False):
    """THE restyle: table, palette, application style sheet, every styled widget, repaint."""
    from PyQt6.QtWidgets import QApplication, QWidget
    app = app or QApplication.instance()
    use(mode)
    if palette:                                   # the classic windows' palette (the main window has none)
        from nfua_common.qt import mode as qmode
        from nfua_common.qt import widgets
        app.setPalette(widgets.dark_palette() if MODE[0] == "dark" else qmode.palette("apps", "light"))
    if sheet is not None:                         # the window's sheet + the shared check boxes / radio buttons
        app.setStyleSheet(_sheet(sheet) + indicators() + menus())
    alive = []
    for ref, source in _styled:
        w = ref()
        if w is None:
            continue
        try:
            w.setStyleSheet(_sheet(source))
        except RuntimeError:                      # the Qt object is gone
            continue
        alive.append((ref, source))
    _styled[:] = alive
    for fn in list(_listeners):
        fn()
    for top in app.topLevelWidgets():
        top.update()
        for c in top.findChildren(QWidget):
            c.update()


def start(app, sheet=None, palette=False, pin=None):
    """Follow the shell-wide mode: now and after every change of the file. Returns the library's
    Follow (call it to stop). pin: a window's own switch "follow" / "dark" / "light" (a value or a
    function returning it; library 0.1.20), changed later with `.set_pin(value)`."""
    from nfua_common.qt import mode as qmode
    stop(app)
    kw = {"pin": pin} if pin is not None else {}
    _started[app] = qmode.follow(app, lambda _c, m: apply(m, app, sheet, palette), which="apps",
                                 set_palette=False, colours=table, **kw)
    return _started[app]


def stop(app):
    fn = _started.pop(app, None)
    if fn:
        fn()


def status_fields():
    return theme.status_fields("apps", has_light=True)
