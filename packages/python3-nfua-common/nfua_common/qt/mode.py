"""The shell-wide dark / light mode for PyQt6 apps (contract: <apps>/notes/theme-mode.md;
the plain part is nfua_common.theme).

    from nfua_common import theme
    from nfua_common.qt import mode as qmode

    def restyle(c, m):                       # c = the colour table in force, m = "dark" | "light"
        app.setStyleSheet(theme.style_sheet(font="Arial", light=(m == "light")) + MY_QSS % c)
        for w in app.topLevelWidgets():
            w.update()                       # painted widgets read the table when they paint

    stop = qmode.follow(app, restyle, which="apps")     # now, and after every change of the file

`follow` sets the application palette (`palette(which)`) and then calls `restyle`. It calls
again only when the mode of `which` really changed. An app that has no light look yet does
not call `follow` at all: it stays dark and reports it (`theme.status_fields(which,
has_light=False)`).

The system's Qt theme (qt6ct) is not involved and never written: an app that follows the mode
sets its own palette. Start the QApplication inside `widgets.plain_platform_theme()` as
before, so qt6ct's palette is not loaded underneath.
"""

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

from nfua_common import theme


def palette(which="apps", mode=None, colours=None):
    """QPalette of a mode ("dark" / "light"; None = the one in force for `which`), from the
    library's colour table or from `colours` (the app's own table with the same role names)."""
    m = mode or theme.mode(which)
    c = colours or theme.table_for(m)
    p = QPalette()
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    for role, name in ((R.Window, "window"), (R.Base, "pane" if m == "light" else "window"),
                       (R.AlternateBase, "bar"), (R.Button, "button"), (R.ToolTipBase, "bar"),
                       (R.Highlight, "accent"), (R.Light, "bar"), (R.Midlight, "line"),
                       (R.Mid, "border"), (R.Dark, "border"), (R.Shadow, "text_faint")):
        p.setColor(role, QColor(c[name]))
    for role in (R.WindowText, R.Text, R.ButtonText, R.ToolTipText):
        p.setColor(role, QColor(c["text"]))
    p.setColor(R.HighlightedText, QColor("#ffffff"))             # on the accent colour, both modes
    p.setColor(R.BrightText, QColor("#ffffff" if m == "dark" else "#000000"))
    p.setColor(R.Link, QColor(c["link"]))
    p.setColor(R.PlaceholderText, QColor(c["text_dim"]))
    for role in (R.WindowText, R.Text, R.ButtonText):
        p.setColor(G.Disabled, role, QColor(c["text_disabled"]))
    return p


def qcolors(which="apps", mode=None):
    """The colour table of a mode as {name: QColor} (for paint code)."""
    m = mode or theme.mode(which)
    return {k: QColor(v) for k, v in theme.table_for(m).items()}


class Follow:
    """What `follow()` returns. Calling it stops following (as the plain function of 0.1.18
    did). `apply(force=False)` looks at the mode again (force=True restyles even when it is
    the same: after the app's own colours or scale changed); `set_pin(setting)` changes the
    app's own switch live; `mode` is the mode shown; `setting` the switch ("follow" without)."""

    def __init__(self, app, restyle, which, set_palette, colours, pin):
        self.app, self.restyle, self.which = app, restyle, which
        self.set_palette, self.colours, self.pin = set_palette, colours, pin
        self.mode = None
        self._stop = None

    @property
    def setting(self):
        v = self.pin() if callable(self.pin) else self.pin
        return v if v in theme.MODES else "follow"

    def set_pin(self, setting):
        """"dark" / "light" pins the look, "follow" (or None) follows the shell again; a
        function is asked at every change. Applies at once. Returns the mode shown."""
        self.pin = setting
        return self.apply()

    def apply(self, force=False):
        m = theme.mode_for(self.setting, self.which)
        a = theme.accent()                       # 0.2.5: a new accent restyles too
        if m == self.mode and a == getattr(self, "accent", None) and not force:
            return m
        self.mode, self.accent = m, a
        c = theme.with_accent(self.colours(m), m) if self.colours else theme.table_for(m)
        if self.set_palette:
            self.app.setPalette(palette(self.which, m, c))
        if self.restyle is not None:
            self.restyle(c, m)
        from nfua_common.qt import dialogs
        dialogs.apply_dialog_polish(self.app, dark=(m == "dark"))
        for w in self.app.topLevelWidgets():
            w.update()
        return m

    def status_fields(self, has_light=True):
        """`theme.status_fields` for this app: with "theme_setting" when it has a switch."""
        return theme.status_fields(self.which, has_light, setting=None if self.pin is None else self.setting)

    def stop(self):
        if self._stop is not None:
            stop, self._stop = self._stop, None
            stop()

    def __call__(self):
        self.stop()


def follow(app=None, restyle=None, which="apps", set_palette=True, colours=None, pin=None):
    """Apply the mode now and after every change of the shell-wide file.

    app: the QApplication (None = the running one). restyle(colours, mode): the app's ONE
    function that rebuilds its style sheet and repaints; called now and whenever the mode
    shown changed. colours(mode) -> the app's own table for that mode (default: the
    library's). set_palette=False leaves the application palette to the app.

    pin (0.1.20): the app's own switch "Follow the shell / Dark / Light": the value
    ("follow" / "dark" / "light") or a function returning it (`lambda: cfg.data.get("theme")`).
    "dark" / "light" pin the look whatever the shell says. After the user changed the switch
    call `f.set_pin(value)`, or `f.apply()` when `pin` is a function.

    Returns a `Follow`: call it to stop following; `.apply(force)`, `.set_pin(setting)`,
    `.mode`, `.setting`, `.status_fields()`."""
    app = app or QApplication.instance()
    if app is None:
        raise RuntimeError("qt.mode.follow needs a QApplication")
    f = Follow(app, restyle, which, set_palette, colours, pin)
    f.apply()
    f._stop = theme.on_change(f.apply)
    return f
