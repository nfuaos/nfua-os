"""Access-key underlines the classic desktop way (house rule for every shell app).

The underline under the F of "File", the O of "OK", a tab's or a label's access key is NOT
drawn all the time. It appears while Alt is held and while the menus are used from the
keyboard (Alt tapped: the menu bar is in keyboard mode; Alt+F: the menu is open; a context
menu opened with the Menu key or Shift+F10), and goes away when that ends: menu closed, Esc,
a mouse click, another window. A menu opened with the mouse shows none. The access keys
themselves work all the time; only the drawing changes.

    from nfua_common.qt import accesskeys
    app = QApplication(sys.argv)
    accesskeys.install(app)                 # BEFORE app.setStyleSheet(...)
    app.setStyleSheet(...)

`install` wraps the application's style in `accesskeys.Style` (menu bar, menus, push buttons,
check boxes, radio buttons, group boxes, tabs, labels with a buddy: everything Qt's styles
draw) and watches the keys. An app with its own proxy style derives it from `Style` and passes
it: `accesskeys.install(app, style=MyStyle("Fusion"))`. An app that paints texts itself asks
`accesskeys.shown()` or passes its flags through `accesskeys.flags(...)`; it is repainted
whenever the state changes.

Model: nfua-taskmgr/src/theme.cpp (`setUnderlines`, `AltWatcher`), nfua-notepad `NPStyle` +
`MnemonicFilter`, nfua-devmgr/mnemonics.py.
"""

import sys
from PyQt6.QtCore import QEvent, QObject, Qt, QTimer
from PyQt6.QtGui import QContextMenuEvent, QGuiApplication
from PyQt6.QtWidgets import QApplication, QMenuBar, QProxyStyle, QStyle
from nfua_common import legacy

_state = {"shown": False, "watcher": None}
_SHOW, _HIDE = int(Qt.TextFlag.TextShowMnemonic), int(Qt.TextFlag.TextHideMnemonic)


def shown():
    """True while the underlines are to be drawn."""
    return _state["shown"]


def set_shown(on):
    """Switch the underlines and repaint what is visible. The watcher does this; tests and
    screenshots may call it."""
    on = bool(on)
    if _state["shown"] == on:
        return
    _state["shown"] = on
    for w in QApplication.allWidgets():
        if w.isVisible():
            w.update()


def flags(text_flags=0):
    """`text_flags` (Qt.TextFlag / alignment bits, as int) with the mnemonic bit as it must be
    now: for apps that draw labels themselves (`painter.drawText(rect, accesskeys.flags(f), s)`).
    '&File' is then drawn as 'File' with or without the underline, never as '&File'."""
    f = int(text_flags) & ~(_SHOW | _HIDE)
    return f | (_SHOW if _state["shown"] else _HIDE)


def plain(text):
    """'&File' -> 'File', 'Fish && Chips' -> 'Fish & Chips': the label without its marker."""
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&")


def keyboard_menus_active():
    """A menu is open, or a menu bar is in keyboard mode (one of its titles is highlighted)."""
    if QApplication.activePopupWidget() is not None:
        return True
    return any(isinstance(w, QMenuBar) and w.isVisible() and w.activeAction() is not None
               for w in QApplication.allWidgets())


class Style(QProxyStyle):
    """Proxy style that draws the underlines only while `shown()`. Derive an app's own proxy
    style from it; when overriding `styleHint` or `drawItemText`, call the base class."""

    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if hint == QStyle.StyleHint.SH_UnderlineShortcut:
            return 1 if _state["shown"] else 0
        return super().styleHint(hint, option, widget, returnData)

    def drawItemText(self, painter, rect, text_flags, palette, enabled, text, *role):
        return super().drawItemText(painter, rect, flags(text_flags), palette, enabled, text, *role)


class Watcher(QObject):
    """Application event filter that turns the underlines on and off."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.alt_down = False
        self._pending = False

    def recheck(self):
        """After the current event has been handled: keep the underlines only while Alt is
        held, a menu is open or a menu bar is walked with the keyboard."""
        if not _state["shown"] or self._pending:
            return
        self._pending = True
        QTimer.singleShot(0, self._settle)

    def _settle(self):
        self._pending = False
        if self.alt_down and not QGuiApplication.queryKeyboardModifiers() & Qt.KeyboardModifier.AltModifier:
            self.alt_down = False            # the release went elsewhere (a task switcher's grab)
        if not self.alt_down and not keyboard_menus_active():
            set_shown(False)

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Type.KeyPress:
            if ev.key() == Qt.Key.Key_Alt:
                if not ev.isAutoRepeat():
                    self.alt_down = True
                    set_shown(True)
            else:
                self.recheck()
        elif t == QEvent.Type.KeyRelease:
            if ev.key() == Qt.Key.Key_Alt and not ev.isAutoRepeat():
                self.alt_down = False
            self.recheck()                   # after the menu bar took (or left) its keyboard mode
        elif t == QEvent.Type.ContextMenu:
            if ev.reason() == QContextMenuEvent.Reason.Keyboard:
                set_shown(True)              # Menu key / Shift+F10: the menu is used by keyboard
                self.recheck()               # ...unless nothing opened
        elif t == QEvent.Type.Hide:
            if _state["shown"] and obj.isWidgetType() and obj.isWindow():
                self.recheck()               # a menu closed
        elif t in (QEvent.Type.MouseButtonPress, QEvent.Type.ApplicationDeactivate):
            if _state["shown"]:
                self.alt_down = False
                if t == QEvent.Type.ApplicationDeactivate or QApplication.activePopupWidget() is None:
                    set_shown(False)
        return False


def _unwrap_stylesheet_style(style):
    cur = style
    seen = set()
    while cur is not None and cur.metaObject().className() == "QStyleSheetStyle":
        if id(cur) in seen:
            return None
        seen.add(id(cur))
        cur = next((c for c in cur.children() if isinstance(c, QStyle)), None)
    return cur


def _find_in_chain(style, cls):
    cur = _unwrap_stylesheet_style(style)
    seen = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, cls):
            return cur
        cur = cur.baseStyle() if isinstance(cur, QProxyStyle) else None
    return None


def install(app=None, style=None):
    """Apply the rule to the whole application: wrap its style and watch its keys. Call it
    after creating the QApplication and BEFORE `app.setStyleSheet` (a style sheet set first
    is kept by Qt, but setting it afterwards is the order that is tested).

    style=None:   wrap the current style in `accesskeys.Style` (preserving any custom
                  QProxyStyle and `NfuaDialogStyle` without deleting them).
    style=<Style object>: the app's own proxy style, derived from `accesskeys.Style`.
    style=False:  leave the style alone; the app draws by `shown()` / `flags()` only.
    Returns the Watcher. A second call replaces the first watcher."""
    app = app or QApplication.instance()
    dialogs_mod = sys.modules.get("nfua_common.qt.dialogs")
    ds = _find_in_chain(app.style(), dialogs_mod.NfuaDialogStyle) if dialogs_mod is not None else None
    if style is None:
        existing_ak = _find_in_chain(app.style(), Style)
        if existing_ak is not None:
            style = existing_ak
        elif ds is not None:
            inner = ds.baseStyle()
            style = Style(inner) if inner is not None else Style(ds.name() or "Fusion")
            ds.setBaseStyle(style)
        else:
            cur = _unwrap_stylesheet_style(app.style())
            style = Style(cur) if cur is not None else Style(app.style().name() or "Fusion")
            app.setStyle(style)
    elif style:
        if ds is not None:
            if style is not ds.baseStyle():
                ds.setBaseStyle(style)
        else:
            app.setStyle(style)
    if style:
        for attr in legacy.all_names("attr", "_nfua_common_accesskey_style"):
            setattr(app, attr, style)                     # keep the Python object alive (old name: apps test it)
        if ds is None and getattr(app, "_nfua_dialog_polish_applied", False):
            from nfua_common.qt import dialogs
            dialogs.apply_dialog_polish(app)
    old = _state["watcher"]
    if old is not None:
        try:
            app.removeEventFilter(old)
        except RuntimeError:
            pass
    w = Watcher(app)
    app.installEventFilter(w)
    _state["watcher"] = w
    _state["shown"] = False
    return w
