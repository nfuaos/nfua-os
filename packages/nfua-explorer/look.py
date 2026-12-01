"""Every interface colour of the Explorer, in ONE table with a dark and a light value
(contract: the shell notes' theme-mode.md, key "apps").

    from look import K
    p.fillRect(rc, K.nav)                 # a QColor of the look in force, read when painting
    "background:%(nav)s;" % K             # the same colour as style sheet text
    look.styled(widget, "QLineEdit{background:%(field)s;}")     # restyled when the look changes
    look.on_restyle(widget, fn)           # fn(widget) now and on every change

Nothing here is fixed when a widget is built: paint code reads `K.<role>` when it paints,
style sheets are templates filled from the table by `apply()`.  `apply(mode)` is the
Explorer's one `restyle`: it switches the table, sets the application palette and style
sheet, refills every registered style sheet and repaints.  The table starts dark and stays
dark until `apply("light")` is called, so a program that imports the Explorer's code and
never follows the shell-wide mode (the Desktop, until it does) looks as before.

Pictures and content keep their colours and are not in the table: folder and file icons, the
film strip of video thumbnails, the green / yellow of a running copy.
"""
import json
import os
import re
import weakref

from PyQt6.QtCore import QFileSystemWatcher, QTimer
from PyQt6.QtGui import QColor, QPalette

DEFAULT_ACCENT = "#0078d7"
_HEX_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")


def _live_accent():
    """Shell-wide accent colour from nfua_common.theme.accent(), else DEFAULT_ACCENT."""
    try:
        import exwire  # noqa: F401
        from nfua_common import theme
        c = str(theme.accent() or "").strip().lower()
        if len(c) == 7 and c[0] == "#" and QColor(c).isValid():
            return c
    except Exception:
        pass
    return DEFAULT_ACCENT


_ACCENT0 = _live_accent()

# role: (dark, light).  "#rrggbb", or "#aarrggbb" for a see-through colour.
PAIRS = {
    # ---- the window
    "title":        ("#2b2b2b", "#ffffff"),     # own title bar (only without the system frame)
    "title_inactive": ("#9d9d9d", "#999999"),   # its text and buttons when the window is not active
    "window_frame": ("#4a4a4a", "#adadad"),     # 1 px around a window without the system frame
    "tabrow":       ("#000000", "#f5f6f7"),     # File / Home / Share / View row
    "tabrow_line":  ("#000000", "#dadbdc"),     # 1 px under it (light only: dark has the row's own colour)
    "tab_hover":    ("#2f2f2f", "#e3e4e6"),
    "file":         ("#5e5a5a", "#1979ca"),     # the File tab
    "file_hover":   ("#757171", "#106ebe"),
    "manage":       ("#bfee9b", "#bfee9b"),     # contextual tab (Drive Tools ...)
    "manage_text":  ("#000000", "#000000"),
    "edition_bg":   ("#1f1f1f", "#ffffff"),     # Simple / Full switch
    "edition_hover": ("#3a3a3a", "#e5f3ff"),
    "edition_off":  ("#5a5a5a", "#adadad"),
    "help_hover":   ("#1e90ff", "#1e90ff"),
    "qat_line":     ("#6a6a6a", "#c0c0c0"),     # quick access toolbar in the title bar
    "qat_hover":    ("#28ffffff", "#1a000000"),
    "qat_sheet":    ("#f5f5f5", "#f5f5f5"),
    "qat_tick":     ("#e8562a", "#e8562a"),
    "close_hover":  ("#e81123", "#e81123"),
    "close_down":   ("#f1707a", "#f1707a"),
    "caption_hover": ("#24ffffff", "#1a000000"),
    "caption_down": ("#3cffffff", "#33000000"),
    # ---- shared
    "bg":           ("#202020", "#ffffff"),     # file list, This PC
    "pc_bg":        ("#2b2b2b", "#ffffff"),     # This PC page (dark: as it always showed; the code once meant "bg")
    "nav":          ("#191919", "#ffffff"),     # navigation pane, address and search field
    "chrome":       ("#191919", "#f5f6f7"),     # the address row around those fields
    "chrome_line":  ("#191919", "#dadbdc"),     # 1 px under it (light only)
    "text":         ("#ffffff", "#000000"),
    "dim":          ("#dedede", "#444444"),     # secondary text
    "disabled":     ("#6d6d6d", "#6d6d6d"),
    "border":       ("#535353", "#d9d9d9"),     # field outlines
    "hover":        ("#4d4d4d", "#e5f3ff"),     # row under the pointer
    "selfocus":     ("#777777", "#cce8ff"),     # selected, the list has the keyboard
    "sel":          ("#333333", "#d9d9d9"),     # selected, it has not
    "accent":       (_ACCENT0, _ACCENT0),
    "on_accent":    ("#ffffff", "#ffffff"),     # text and glyphs on the accent, on red, on the File tab
    "link":         ("#4cc2ff", "#0066cc"),
    "bar":          ("#26a0da", "#26a0da"),     # used space, drop line, drag count
    "bar_full":     ("#da2626", "#da2626"),
    "splitter":     ("#191919", "#ffffff"),
    # ---- address row
    "arrow_hover":  ("#5fb7f5", "#0067c0"),     # Back / Forward / Up under the pointer
    "crumb_hover":  ("#4d4d4d", "#cce8ff"),     # the part of the address under the pointer
    "crumb_near":   ("#3a3a3a", "#e5f3ff"),     # its other half, the two buttons at the end
    "field":        ("#1f1f1f", "#ffffff"),     # read-only text fields in dialogs
    "field_focus":  ("#7a7a7a", _ACCENT0),     # search box frame with the keyboard
    "search_glyph": ("#c8c8c8", "#6d6d6d"),
    # ---- navigation pane
    "nav_hover":    ("#2d2d2d", "#e5f3ff"),
    "nav_current":  ("#333333", "#cce8ff"),
    "nav_current_hover": ("#4d4d4d", "#b8dcf8"),
    "nav_sep":      ("#4a4a4a", "#d9d9d9"),
    "chevron_closed": ("#a0a0a0", "#6d6d6d"),   # a folded branch
    "unpin":        ("#c42b1c", "#c42b1c"),
    # ---- file list
    "head_text":    ("#dedede", "#4c607a"),     # column headers
    "head_line":    ("#636363", "#e5e5e5"),
    "head_hover":   ("#434343", "#d9ebf9"),
    "head_pressed": ("#838383", "#bcdcf4"),
    "cell_sel_hover": ("#8a8a8a", "#b8dcf8"),   # icon views: selected and under the pointer
    "cell_sel_idle": ("#454545", "#d9d9d9"),    # selected, the list has not the keyboard
    "edit_bg":      ("#ffffff", "#ffffff"),     # renaming in place
    "edit_text":    ("#000000", "#000000"),
    "empty_text":   ("#b0b0b0", "#6d6d6d"),     # "This folder is empty."
    "group_chevron": ("#c0c0c0", "#6d6d6d"),    # This PC group headers
    "group_hover":  ("#9ad1ff", "#0066cc"),
    "group_line":   ("#2b2b2b", "#e2e2e2"),
    # ---- folder tabs
    "ftab":         ("#262626", "#f0f0f0"),
    "ftab_text":    ("#d6d6d6", "#333333"),
    "ftab_hover":   ("#333333", "#e5f3ff"),
    "ftab_plus":    ("#e0e0e0", "#444444"),
    "ftab_close":   ("#d0d0d0", "#5a5a5a"),
    "pane_mark_idle": ("#3a3a3a", "#d9d9d9"),   # line over the pane that is not the active one
    # ---- status bar
    "status":       ("#333333", "#ffffff"),
    "status_line":  ("#f7f7f7", "#c0c0c0"),
    "toggle_on":    ("#666666", "#cce8ff"),     # the two view buttons at its right end
    "toggle_on_edge": ("#b9b9b9", "#99d1ff"),
    "toggle_hover": ("#4d4d4d", "#e5f3ff"),
    # ---- menus, tooltips, scroll bars
    "menu_bg":      ("#2b2b2b", "#f2f2f2"),
    "menu_border":  ("#a0a0a0", "#a0a0a0"),
    "menu_hover":   ("#414141", "#91c9f7"),
    "menu_sep":     ("#808080", "#c5c5c5"),
    "menu_glyph":   ("#b8b8b8", "#5a5a5a"),     # the muted line symbols of menu entries (menuglyphs.py)
    "tip_bg":       ("#2b2b2b", "#ffffff"),
    "tip_border":   ("#767676", "#767676"),
    "scroll_track": ("#171717", "#f0f0f0"),
    "scroll_handle": ("#4d4d4d", "#cdcdcd"),
    "scroll_handle_hover": ("#7a7a7a", "#a6a6a6"),
    # ---- dialogs
    "dialog":       ("#2b2b2b", "#f0f0f0"),
    "button":       ("#333333", "#e1e1e1"),
    "button_hover": ("#3d3d3d", "#e5f1fb"),
    "button_pressed": ("#666666", "#cce4f7"),
    "button_border": ("#9b9b9b", "#adadad"),
    "button_border_hover": ("#d6d6d6", _ACCENT0),
    "button_border_off": ("#555555", "#bfbfbf"),
    "progress_track": ("#e6e6e6", "#e6e6e6"),   # also the used-space bar of a drive
    "progress_border": ("#bcbcbc", "#bcbcbc"),
    "progress_chunk": ("#06b025", "#06b025"),
    "prop_line":    ("#555555", "#d9d9d9"),     # Properties: line between blocks
    "prop_veil":    ("#cd2b2b2b", "#cdf0f0f0"), # over a block the user has hidden
    "prop_hidden_text": ("#c8c8c8", "#444444"),
    "pie_edge":     ("#1a1a1a", "#808080"),
    "pie_free":     ("#c8c8c8", "#c8c8c8"),
    "drop_shade":   ("#32" + _ACCENT0[1:], "#32" + _ACCENT0[1:]), # where a dragged block would land
    # ---- copy window
    "glyph_hover":  ("#454545", "#e5f1fb"),     # pause / cancel buttons
    "copy_track":   ("#3d3d3d", "#e6e6e6"),
    "copy_frame":   ("#707070", "#bcbcbc"),
    "graph_bg":     ("#2b2b2b", "#ffffff"),
    "graph_line":   ("#ffffff", "#000000"),     # the speed line
    "graph_label_bg": ("#c82b2b2b", "#c8ffffff"),
    "rule":         ("#3a3a3a", "#dfdfdf"),     # thin lines between rows
    "option_hover": ("#3d3d3d", "#e5f3ff"),     # Replace / Skip / Keep both
    "option_frame": ("#5a5a5a", "#99d1ff"),
    "sub_text":     ("#a0a0a0", "#6d6d6d"),
    # ---- panels of the optional features
    "star":         ("#ffc83d", "#f7a800"),     # rating
    "star_edge":    ("#8a8a8a", "#8a8a8a"),
    "star_empty":   ("#2b2b2b", "#ffffff"),
    "info_edge":    ("#2f2f2f", "#e5e5e5"),     # details pane, left edge
    "note":         ("#b8b8b8", "#5a5a5a"),     # explanations under a heading
    "key_text":     ("#a8a8a8", "#6d6d6d"),     # "Size:", "Modified:" in the details pane
    "sel_bar":      ("#1e3a52", "#cce8ff"),     # selection mode bar
    "sel_bar_hover": ("#2c5577", "#b8dcf8"),
    "sel_bar_edge": ("#4b8fc4", "#7ab8e8"),
    "sel_bar_off":  ("#7b8a96", "#6d7a86"),
    "grid":         ("#333333", "#e5e5e5"),     # batch rename table
    "changed":      ("#7fd1ff", "#0066cc"),     # a name that will change
    "notice_bg":    ("#433519", "#fff4ce"),     # yellow info bar above the list (hibernated/unclean NTFS)
    "notice_line":  ("#6b5a2a", "#e6d38a"),
    "warn":         ("#ff9c9c", "#c42b1c"),
    "warn_note":    ("#ff9a9a", "#c42b1c"),
    "slider_groove": ("#6d6d6d", "#a0a0a0"),    # icon size slider in the status bar
    "slider_handle": ("#d0d0d0", "#5a5a5a"),
    "slider_handle_hover": ("#ffffff", "#000000"),
    "sep_item":     ("#808080", "#808080"),     # separator rows in "Arrange this menu"
    "drop_shade_menu": ("#3c" + _ACCENT0[1:], "#3c" + _ACCENT0[1:]),
    # ---- application palette (what Qt's own widgets take)
    "pal_window":   ("#2b2b2b", "#f0f0f0"),
    "pal_base":     ("#202020", "#ffffff"),
    "pal_alt":      ("#262626", "#f5f5f5"),
    "pal_placeholder": ("#a0a0a0", "#6d6d6d"),
    "pal_mid":      ("#555555", "#a0a0a0"),
    "pal_dark":     ("#1a1a1a", "#a0a0a0"),
    "pal_light":    ("#555555", "#ffffff"),
    "pal_midlight": ("#444444", "#e3e3e3"),
    "pal_shadow":   ("#000000", "#696969"),
}

MODES = ("dark", "light")


def _css(value):
    """Style sheet text of a table value ("#aarrggbb" -> "rgba(r,g,b,a)")."""
    if len(value) == 9:
        return "rgba(%d,%d,%d,%d)" % (int(value[3:5], 16), int(value[5:7], 16), int(value[7:9], 16), int(value[1:3], 16))
    return value


_ACCENT_ROLES = ("accent", "drop_shade", "drop_shade_menu", "field_focus", "button_border_hover")


class Table:
    """K.role -> QColor, K["role"] -> style sheet text, both of the look in force."""

    def __init__(self):
        self.mode = "dark"
        self._q = {}
        self._accent = _ACCENT0

    def _sync_accent(self):
        cur = _live_accent()
        if cur != self._accent:
            self._accent = cur
            PAIRS["accent"] = (cur, cur)
            PAIRS["drop_shade"] = ("#32" + cur[1:], "#32" + cur[1:])
            PAIRS["drop_shade_menu"] = ("#3c" + cur[1:], "#3c" + cur[1:])
            PAIRS["field_focus"] = ("#7a7a7a", cur)
            PAIRS["button_border_hover"] = ("#d6d6d6", cur)
            for k in _ACCENT_ROLES:
                self._q.pop(k, None)
        return cur

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if name in _ACCENT_ROLES:
            self._sync_accent()
        q = self._q
        if name not in q:
            try:
                q[name] = QColor(PAIRS[name][self.mode == "light"])
            except KeyError:
                raise AttributeError("look: no colour role %r" % name) from None
        return q[name]

    def __getitem__(self, name):
        if name in _ACCENT_ROLES:
            self._sync_accent()
        return _css(PAIRS[name][self.mode == "light"])

    def hex(self, name):
        """The plain table value ("#rrggbb" / "#aarrggbb")."""
        if name in _ACCENT_ROLES:
            self._sync_accent()
        return PAIRS[name][self.mode == "light"]

    def _switch(self, mode):
        if mode not in MODES:
            raise ValueError("look: mode is 'dark' or 'light', not %r" % (mode,))
        self.mode = mode
        self._q = {}


K = Table()

_styled = weakref.WeakKeyDictionary()       # widget -> template text or function() -> text
_hooks = weakref.WeakKeyDictionary()        # widget -> [fn(widget), ...]
_after = []                                 # fn(mode): caches to drop, module-level things


def _fill(widget, source):
    widget.setStyleSheet(source() if callable(source) else source % K)


def styled(widget, source):
    """Give `widget` a style sheet that follows the look: `source` is a template with
    %(role)s places, or a function that returns the text (it reads K itself)."""
    _styled[widget] = source
    _fill(widget, source)
    return widget


def on_restyle(widget, fn):
    """Call fn(widget) now and after every change of the look (palettes, anything that is
    not a style sheet).  Kept only as long as the widget lives.  fn is a plain function or a
    bound method (held weakly); a lambda that names the widget's owner would keep both alive."""
    fn(widget)
    if getattr(fn, "__self__", None) is not None:
        fn = weakref.WeakMethod(fn)          # a method of the widget's owner must not keep both alive
    _hooks.setdefault(widget, []).append(fn)
    return widget


def after_apply(fn):
    """fn(mode) after every change of the look, for things without a widget (picture caches)."""
    _after.append(fn)
    return fn


def palette():
    """The application palette of the look in force."""
    p = QPalette()
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    for role, name in ((R.Window, "pal_window"), (R.WindowText, "text"), (R.Base, "pal_base"),
                       (R.AlternateBase, "pal_alt"), (R.Text, "text"), (R.Button, "button"),
                       (R.ButtonText, "text"), (R.BrightText, "text"), (R.Highlight, "accent"),
                       (R.HighlightedText, "on_accent"), (R.ToolTipBase, "tip_bg"), (R.ToolTipText, "text"),
                       (R.PlaceholderText, "pal_placeholder"), (R.Link, "link"), (R.Mid, "pal_mid"),
                       (R.Dark, "pal_dark"), (R.Light, "pal_light"), (R.Midlight, "pal_midlight"),
                       (R.Shadow, "pal_shadow")):
        p.setColor(role, getattr(K, name))
    for role in (R.WindowText, R.Text, R.ButtonText):
        p.setColor(G.Disabled, role, K.disabled)
    return p


def apply(mode=None, app=None):
    """The Explorer's one restyle: put the look `mode` ("dark" / "light"; None = keep) in force
    for the whole program.  Open windows change at once and keep their state."""
    from PyQt6.QtWidgets import QApplication
    import widgets
    K._sync_accent()
    _frames_cache["sig"] = None
    if mode is not None and mode != K.mode:
        K._switch(mode)
    app = app or QApplication.instance()
    for fn in list(_after):
        fn(K.mode)
    if app is not None:
        app.setPalette(palette())
        app.setStyleSheet(widgets.style_sheet())
        try:
            from nfua_common.qt import dialogs
            dialogs.apply_dialog_polish(app, dark=(K.mode == "dark"))
        except ImportError:
            pass
    for w, source in list(_styled.items()):
        try:
            _fill(w, source)
        except RuntimeError:                 # the Qt object is gone already
            pass
    for w, fns in list(_hooks.items()):
        for fn in list(fns):
            if isinstance(fn, weakref.WeakMethod):
                fn = fn()
                if fn is None:
                    continue
            try:
                fn(w)
            except RuntimeError:
                pass
    if app is not None:
        for w in app.allWidgets():
            w.update()
    return K.mode


def pairs_check():
    """[] or what is wrong with the table (a value that is not a colour, a role without a pair)."""
    bad = []
    for name, pair in PAIRS.items():
        if len(pair) != 2 or not all(isinstance(v, str) and len(v) in (7, 9) and QColor(v).isValid() for v in pair):
            bad.append(name)
    return bad


# --------------------------------------------------------------------------
# nfua-frames parity (title_active, title_follow_accent, button_side, corner_radius)
# --------------------------------------------------------------------------

DEFAULT_FRAMES = {
    "title_active": None,
    "title_follow_accent": False,
    "button_side": "right",
    "corner_radius": 0,
}

_frames_cache = {"sig": None, "data": dict(DEFAULT_FRAMES)}


def frames_settings_path():
    """Path to nfua-frames settings JSON ($NFUA_FRAMES_SETTINGS or ~/.config/nfua/frames/settings.json)."""
    env_p = os.environ.get("NFUA_FRAMES_SETTINGS")
    if env_p:
        return env_p
    p = None
    try:
        import exwire  # noqa: F401
        from nfua_common import paths
        p = paths.config_dir("frames", "settings.json")
    except Exception:
        pass
    if not p:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        p = os.path.join(base, "nfua", "frames", "settings.json")
    if not os.path.exists(p):
        alt = os.path.join(os.path.dirname(p), "config.json")
        if os.path.exists(alt):
            return alt
    return p


def _parse_bool(val, default=False):
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off"):
            return False
    return default


def _parse_button_side(data):
    side = data.get("button_side")
    if side in ("left", "right"):
        return side
    layout = data.get("button_layout")
    if isinstance(layout, str) and "|" in layout:
        left_p, right_p = layout.split("|", 1)
        if any(c in left_p for c in "CHM") and not any(c in right_p for c in "CHM"):
            return "left"
    return "right"


def frames_settings(refresh=False):
    """Read nfua-frames parity settings cleanly, caching by file stat."""
    p = frames_settings_path()
    try:
        st = os.stat(p)
        sig = (st.st_mtime_ns, st.st_size, st.st_ino, p)
    except OSError:
        sig = (None, p)
    if not refresh and sig == _frames_cache["sig"]:
        return dict(_frames_cache["data"])
    out = dict(DEFAULT_FRAMES)
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = None
    if isinstance(data, dict):
        ta = data.get("title_active")
        if isinstance(ta, str) and _HEX_RE.match(ta.strip()):
            out["title_active"] = "#" + ta.strip().lstrip("#").lower()
        out["title_follow_accent"] = _parse_bool(data.get("title_follow_accent"), False)
        out["button_side"] = _parse_button_side(data)
        cr = data.get("corner_radius", 0)
        if not isinstance(cr, bool):
            try:
                out["corner_radius"] = max(0, min(12, int(cr)))
            except (TypeError, ValueError):
                pass
    _frames_cache["sig"] = sig
    _frames_cache["data"] = out
    return dict(out)


def watch_frames(callback, app=None):
    """Watch nfua-frames settings for live changes; returns stop()."""
    from PyQt6.QtWidgets import QApplication
    app = app or QApplication.instance()
    parent = app if app is not None else None
    p = frames_settings_path()
    folder = os.path.dirname(os.path.abspath(p))
    w = QFileSystemWatcher(parent)
    timer = QTimer(parent)
    timer.setSingleShot(True)
    timer.setInterval(120)
    state = {"live": True, "path": p, "folder": folder}

    def sync_paths():
        cur_p = frames_settings_path()
        cur_folder = os.path.dirname(os.path.abspath(cur_p))
        state["path"], state["folder"] = cur_p, cur_folder
        cur_parent = os.path.dirname(cur_folder)
        watched = set(w.files() + w.directories())
        for d in (cur_parent, cur_folder):
            if d and os.path.isdir(d) and d not in watched:
                w.addPath(d)
        if os.path.exists(cur_p) and cur_p not in watched:
            w.addPath(cur_p)

    def settle():
        if not state["live"]:
            return
        sync_paths()
        _frames_cache["sig"] = None
        callback()

    def changed(_arg=None):
        if state["live"]:
            timer.start()

    sync_paths()
    w.directoryChanged.connect(changed)
    w.fileChanged.connect(changed)
    timer.timeout.connect(settle)

    def stop():
        if not state["live"]:
            return
        state["live"] = False
        for obj, sigs in ((w, ("directoryChanged", "fileChanged")), (timer, ("timeout",))):
            try:
                obj.blockSignals(True)
                for s in sigs:
                    try:
                        getattr(obj, s).disconnect()
                    except TypeError:
                        pass
            except RuntimeError:
                continue
        try:
            timer.stop()
            paths_list = w.files() + w.directories()
            if paths_list:
                w.removePaths(paths_list)
            w.deleteLater()
            timer.deleteLater()
        except RuntimeError:
            pass

    return stop
