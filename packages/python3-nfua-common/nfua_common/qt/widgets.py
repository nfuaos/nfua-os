"""Small Qt helpers every app repeats: quick start-up environment, dark palette, the common
style sheet, raising a window.

    from nfua_common.qt import widgets
    with widgets.plain_platform_theme():          # ~70 ms faster start for self-styled apps
        app = QApplication(sys.argv)
    app.setPalette(widgets.dark_palette())
    app.setStyleSheet(theme.style_sheet())
    widgets.raise_window(win)                     # past focus-stealing prevention
    widgets.offscreen_gui_app()                   # installers: draw an icon with no screen
    ins.icon_bytes("nfua-x", 48, widgets.png_bytes(app_icon(), 48))
    widgets.region_numbers(spin_box)              # the shell-wide number format (nfua_common.fmt)

Model: nfua-notepad / nfua-paint / twincmd (QT_QPA_PLATFORMTHEME=generic only while the
application object is created, then put back so started programs do not inherit it),
nfua-explorer/widgets.py `dark_palette`, nfua-alttab `activate` for the raise.
"""

import contextlib
import os

from PyQt6.QtCore import QBuffer, QEvent, QIODevice, QLocale, QObject, Qt
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QColor, QGuiApplication, QIcon, QImage, QPalette, QPixmap

from nfua_common import theme, x11


@contextlib.contextmanager
def plain_platform_theme(drop_gl=False):
    """Create the QApplication inside this block: Qt skips loading the desktop's platform theme
    (qt6ct), which a self-styled app does not use. `drop_gl=True` also skips the GL stack
    (QT_XCB_GL_INTEGRATION=none: far less memory for raster-painted daemons). The variables are
    restored afterwards, so programs the app starts get the session's values."""
    names = {"QT_QPA_PLATFORMTHEME": "generic"}
    if drop_gl:
        names["QT_XCB_GL_INTEGRATION"] = "none"
    old = {k: os.environ.get(k) for k in names}
    os.environ.update(names)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def offscreen_gui_app(name="nfua_common"):
    """A QGuiApplication for drawing without any screen (installers that draw their icon):
    the existing one, or a new one on the offscreen platform with DISPLAY dropped, so nothing
    can appear on the real desktop. Keep the returned object alive while you draw."""
    app = QGuiApplication.instance()
    if app is None:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ.pop("DISPLAY", None)
        app = QGuiApplication([name])
    return app


def png_bytes(source, size=None):
    """PNG data of a QIcon, QPixmap or QImage, for `Installer.icon_bytes(name, size, data)`.
    `size` (pixels, square) is needed for a QIcon and scales a pixmap or image when given."""
    if isinstance(source, QIcon):
        if not size:
            raise ValueError("png_bytes: a QIcon needs a size")
        img = source.pixmap(size, size).toImage()
    elif isinstance(source, QPixmap):
        img = source.toImage()
    else:
        img = QImage(source)
    if size and (img.width(), img.height()) != (size, size):
        img = img.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if img.isNull() or not img.save(buf, "PNG"):
        raise ValueError("png_bytes: nothing to save")
    return bytes(buf.data())


def dark_palette(colours=None):
    c = colours or theme.DARK
    p = QPalette()
    R = QPalette.ColorRole
    for role, name in ((R.Window, "window"), (R.Base, "window"), (R.AlternateBase, "bar"),
                       (R.Button, "button"), (R.ToolTipBase, "bar"), (R.Highlight, "accent")):
        p.setColor(role, QColor(c[name]))
    for role in (R.WindowText, R.Text, R.ButtonText, R.ToolTipText, R.HighlightedText, R.BrightText):
        p.setColor(role, QColor(c["text"]))
    p.setColor(R.Link, QColor(c["link"]))
    p.setColor(R.PlaceholderText, QColor(c["text_dim"]))
    for role in (R.WindowText, R.Text, R.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(c["text_disabled"]))
    return p


def us_numbers(widget):
    """0.1.4 only, kept for its callers: fixed English (United States) number form. Since 0.1.5
    the format is the user's choice: use `region_numbers(widget)`. A QSpinBox,
    QDoubleSpinBox or any widget that formats or reads numbers itself follows the session's
    locale (Ukrainian here: '1 234,5'); this gives that one widget, and its children, the US
    number form. Returns the widget. (QLocale.setDefault would do it for the whole app but
    changes how Qt writes dates too, which stay in the session's format.)"""
    widget.setLocale(QLocale(QLocale.Language.English, QLocale.Country.UnitedStates))
    return widget


def region_locale():
    """The QLocale of the shell-wide number format (`nfua_common.fmt.region()["numbers"]`)."""
    from nfua_common import fmt
    name = fmt.region()["numbers"]
    return QLocale.c() if name == "C" else QLocale(name)


def region_numbers(widget):
    """Give one widget that formats or reads numbers itself (QSpinBox, QDoubleSpinBox) the
    shell-wide number format instead of the process locale. Returns the widget. Call it again
    from a `fmt.on_change` callback to follow a change. (Never `QLocale.setDefault`: that also
    changes how Qt writes dates.)"""
    widget.setLocale(region_locale())
    return widget


def raise_window(window):
    """Show `window` in front with the keyboard focus, also when the request comes from a
    second start (where xfwm4 would only flash the taskbar button): un-minimize, raise,
    activate through Qt, then ask the window manager as a pager would. On any platform but
    xcb (offscreen tests) only the Qt part runs: no X display is opened. Returns True when the
    window manager was asked."""
    if window.isMinimized():
        window.setWindowState((window.windowState() & ~Qt.WindowState.WindowMinimized)
                              | Qt.WindowState.WindowActive)
    window.show()
    window.raise_()
    window.activateWindow()
    if QGuiApplication.platformName() != "xcb":       # offscreen: winId() is 1, 2... and $DISPLAY may be :0
        return False
    try:
        return x11.activate(int(window.winId()))
    except (OSError, AttributeError):
        return False


# ------------------------------------------------------------------ visible is not painted
class PaintWatch(QObject):
    """Counts the paint events of a widget. `isVisible()` turns true at show(), the first paint
    comes later (after the window is mapped and exposed), so an app that answers its command
    socket quickly can report numbers about a window nobody has seen yet. Keep one of these on
    the window and put `painted` into STATUS; tests wait for it.

        self.paint_watch = widgets.PaintWatch(self)      # in the window
        "painted": self.paint_watch.painted               # in the STATUS answer"""

    def __init__(self, widget):
        super().__init__(widget)
        self.count = 0
        widget.installEventFilter(self)

    @property
    def painted(self):
        return self.count > 0

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Paint:
            self.count += 1
        return False


def wait_painted(widget, timeout=5.0):
    """Run the event loop until `widget` got a paint event from now on (it must be shown);
    True when it did within `timeout` seconds. For tests that run in the app's own process;
    from outside wait for the app's `painted` status, or `testing.hidden.wait_painted`."""
    import time
    watch = PaintWatch(widget)
    app = QApplication.instance()
    end = time.monotonic() + timeout
    try:
        while not watch.count and time.monotonic() < end:
            app.processEvents()
            if not watch.count:
                time.sleep(0.005)
        return watch.count > 0
    finally:
        widget.removeEventFilter(watch)
        watch.setParent(None)
