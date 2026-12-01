"""Dark or light: the look of the taskbar and its popups follows the shell-wide look mode
(~/.config/nfua/shell/theme.json, key "shell"; contract ../notes/theme-mode.md). No file
= dark = the look the taskbar always had.

    look.mode()                  "dark" | "light"
    look.icon(path)              a glyph picture of this folder -> its black twin in light mode
    look.glyph(path)             any picture file: a white one-colour one -> a black copy in light mode
    look.ink(pixbuf)             the same for a picture in memory (a tray icon sent as pixels)
    look.Sheets(screen)          the style sheets on a screen, in order: style.css, then
                                 style-light.css (light mode only), then the user's own file
        .load()                  read them again (after a file or the mode changed)

Colours live only in the two style files, as names (@define-color): style.css holds the dark
set, style-light.css gives the same names their light values. No GTK is loaded by importing this.
"""
import os

import wire  # noqa: F401  (finds the common library)
from nfua_common import theme

HERE = os.path.dirname(os.path.realpath(__file__))
ICONS = os.path.join(HERE, "icons")
LIGHT_ICONS = os.path.join(ICONS, "light")
LIGHT_CSS = os.path.join(HERE, "style-light.css")
WHICH = "shell"


def mode():
    return theme.mode(WHICH)


def is_light():
    return mode() == "light"


def icon(path):
    """The picture to show for a white glyph of icons/: itself, or in light mode its black twin
    (icons/light/<same path>) when there is one."""
    if path and is_light() and path.startswith(ICONS + os.sep):
        twin = os.path.join(LIGHT_ICONS, os.path.relpath(path, ICONS))
        if os.path.exists(twin):
            return twin
    return path


def _one_colour_white(pixels, channels, rowstride, w, h):
    """True for a picture drawn in white / pale grey only (a glyph made for a dark bar): every
    pixel one can see is light and has no colour of its own."""
    seen = 0
    for y in range(h):
        row = pixels[y * rowstride:y * rowstride + w * channels]
        for x in range(0, w * channels, channels):
            if channels == 4 and row[x + 3] < 48:
                continue
            r, g, b = row[x], row[x + 1], row[x + 2]
            if min(r, g, b) < 170 or max(r, g, b) - min(r, g, b) > 28:
                return False
            seen += 1
    return seen > 0


def ink(pixbuf):
    """`pixbuf`, or in light mode, when it is a white one-colour glyph, a copy turned black
    (the same shape and transparency)."""
    if pixbuf is None or not is_light() or pixbuf.get_bits_per_sample() != 8 or not pixbuf.get_has_alpha():
        return pixbuf
    w, h, n, stride = pixbuf.get_width(), pixbuf.get_height(), pixbuf.get_n_channels(), pixbuf.get_rowstride()
    if w * h > 512 * 512:
        return pixbuf
    data = pixbuf.get_pixels()
    if not _one_colour_white(data, n, stride, w, h):
        return pixbuf
    from gi.repository import GdkPixbuf, GLib
    out = bytearray(data)
    for y in range(h):
        for x in range(y * stride, y * stride + w * 4, 4):
            out[x], out[x + 1], out[x + 2] = 255 - out[x], 255 - out[x + 1], 255 - out[x + 2]
    return GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(out)), GdkPixbuf.Colorspace.RGB, True, 8, w, h, stride)


_made = {}


def glyph(path):
    """The file to show for a picture file from anywhere (a launcher's icon in the settings):
    itself, or in light mode, when it is a white one-colour glyph, a black copy kept in
    $XDG_RUNTIME_DIR/nfua/taskbar. Icon names and coloured pictures pass through untouched."""
    if not path or not is_light() or not os.path.isabs(path) or not path.lower().endswith(".png"):
        return path
    twin = icon(path)
    if twin != path:
        return twin
    try:
        stamp = (path, os.path.getmtime(path))
    except OSError:
        return path
    if stamp not in _made:
        _made[stamp] = path
        try:
            from gi.repository import GdkPixbuf
            import hashlib
            pb = GdkPixbuf.Pixbuf.new_from_file(path)
            dark = ink(pb)
            if dark is not pb:
                folder = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "nfua", "taskbar")
                os.makedirs(folder, mode=0o700, exist_ok=True)
                out = os.path.join(folder, "light-%s.png" % hashlib.sha1(("%s %s" % stamp).encode()).hexdigest()[:16])
                dark.savev(out, "png", [], [])
                _made[stamp] = out
        except Exception:                          # an unreadable picture is shown as it is
            pass
    return _made[stamp]


def status_fields():
    return theme.status_fields(WHICH, has_light=True)


FONT_SELECTORS = (".bar", ".winlist", ".flyout", ".volume-osd", "menu", ".barmenu", "window.shutdown",
                  "tooltip label", "tooltip *", ".mixer")


def ui_font():
    """The shell's UI font family (nfua_common.fonts role "ui"), "" when the library cannot say."""
    try:
        __import__("wire")                             # puts the common library on sys.path
        from nfua_common import fonts
        return fonts.family("ui") or ""
    except Exception:
        return ""


def font_css():
    """The taskbar's text in the shell's UI font: one rule over every part that has text."""
    fam = ui_font().replace("\\", "").replace('"', "")
    return '%s { font-family: "%s"; }\n' % (", ".join(FONT_SELECTORS), fam) if fam else ""


class Sheets:
    """The taskbar's style sheets on one screen. The user's file comes last, so it wins in
    both looks."""

    def __init__(self, screen, log=None):
        from gi.repository import Gtk
        import config
        self.log = log or (lambda *a: None)
        # "fonts": the shell's UI font by role (nfua_common.fonts, X2: no font named in the style sheets);
        # None: made by the bar (sizes)
        self.files = [config.DEFAULT_CSS, LIGHT_CSS, "fonts", None, config.USER_CSS]
        self.providers = [Gtk.CssProvider() for _ in self.files]
        for n, p in enumerate(self.providers):
            Gtk.StyleContext.add_provider_for_screen(screen, p, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1 + n)
        self.generated = ""
        self.mode = None
        self.load()

    def set_generated(self, css):
        """Rules the bar works out from its settings (sizes that follow the height), between the
        taskbar's own sheets and the user's file (which still wins)."""
        if css != self.generated:
            self.generated = css
            try:
                self.providers[self.files.index(None)].load_from_data(css.encode())
            except Exception as e:
                self.log("generated style error: %s" % e)

    def load(self):
        from gi.repository import GLib
        self.mode = mode()
        for provider, path in zip(self.providers, self.files):
            try:
                if path is None:
                    provider.load_from_data(self.generated.encode())
                elif path == "fonts":
                    provider.load_from_data(font_css().encode())
                elif os.path.exists(path) and (path != LIGHT_CSS or self.mode == "light"):
                    provider.load_from_path(path)
                else:
                    provider.load_from_data(b"")
            except GLib.Error as e:
                self.log("style error in %s: %s" % (path, e.message))

