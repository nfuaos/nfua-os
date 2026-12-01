"""The desktop background: one picture (fill / fit / stretch / center / tile / span) or a colour.

`compose()` builds the picture for the whole desktop window in screen pixels; it runs on a worker
thread (decoding a big photo takes a moment) and the desktop shows the plain colour until it is
ready.  `from_xfdesktop()` reads what xfdesktop showed, for the take-over; `xfdesktop_background()`
is the same but None when xfdesktop had no background of its own (then the desktop's default stays).
"""
import os
import subprocess

from PyQt6.QtCore import QPoint, QRect, QSize, Qt
from PyQt6.QtGui import QColor, QImage, QImageReader, QPainter

STYLES = [("fill", "Fill"), ("fit", "Fit"), ("stretch", "Stretch"), ("tile", "Tile"),
          ("center", "Center"), ("span", "Span")]
# xfdesktop image-style: 0 none, 1 centered, 2 tiled, 3 stretched, 4 scaled, 5 zoomed, 6 spanning
XFCE_STYLES = {1: "center", 2: "tile", 3: "stretch", 4: "fit", 5: "fill", 6: "span"}
# Background solid colours (Settings > Personalization > Background > Solid color)
COLORS = ["#ff8c00", "#e81123", "#d13438", "#c30052", "#bf0077", "#9a0089", "#881798", "#744da9",
          "#10893e", "#107c10", "#018574", "#2d7d9a", "#0063b1", "#6b69d6", "#8e8cd8", "#8764b8",
          "#038387", "#486860", "#525e54", "#7e735f", "#4c4a48", "#515c6b", "#4a5459", "#000000"]

BUNDLED_NAMES = (
    "nfua-crimson-chevron-4k",
    "nfua-midnight-silk-4k",
    "nfua-ember-ridge-4k",
    "nfua-emerald-blade-4k",
    "nfua-amethyst-eclipse-4k",
)
BUNDLED_TITLES = {
    "nfua-midnight-silk-4k": "Midnight Silk",
    "nfua-ember-ridge-4k": "Ember Ridge",
    "nfua-emerald-blade-4k": "Emerald Blade",
    "nfua-amethyst-eclipse-4k": "Amethyst Eclipse",
    "nfua-crimson-chevron-4k": "Crimson Chevron",
}
_BUNDLED_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")


def _bundled_dirs():
    """Candidate directories for the bundled 4K dark wallpapers: installed package path first,
    then a clean checkout of nfua-backgrounds/artwork (no hardcoded personal paths)."""
    out = []
    env_dir = os.environ.get("NFUA_DESKTOP_BACKGROUNDS_DIR")
    if env_dir:
        out.append(env_dir)
    out.append("/usr/share/backgrounds/nfua")
    try:
        import wire  # noqa: E402
        wire.setup()
        from nfua_common import apps
        f = apps.folder("nfua-backgrounds")
        if f:
            out.append(os.path.join(f, "artwork"))
    except Exception:
        pass
    here = os.path.dirname(os.path.realpath(__file__))
    out.append(os.path.join(os.path.dirname(here), "nfua-backgrounds", "artwork"))
    return out


def bundled_wallpapers():
    """Paths to the 5 bundled 4K dark wallpapers (from /usr/share/backgrounds/nfua or checkout)."""
    for d in _bundled_dirs():
        if not d or not os.path.isdir(d):
            continue
        found, seen = [], set()
        for stem in BUNDLED_NAMES:
            for ext in _BUNDLED_EXTS:
                p = os.path.join(d, stem + ext)
                if os.path.isfile(p):
                    found.append(p)
                    seen.add(os.path.basename(p).lower())
                    break
        if found:
            try:
                for n in sorted(os.listdir(d), key=str.lower):
                    if not n.startswith(".") and n.lower() not in seen and n.lower().endswith(_BUNDLED_EXTS):
                        p = os.path.join(d, n)
                        if os.path.isfile(p):
                            found.append(p)
            except OSError:
                pass
            return found
    return []


def wallpaper_title(path):
    """Friendly name for a bundled or user wallpaper path."""
    stem = os.path.splitext(os.path.basename(path or ""))[0]
    return BUNDLED_TITLES.get(stem) or stem or path


def read_image(path, want=None):
    """A picture file as QImage (turned as its EXIF says), read at reduced size when it is much
    larger than `want` (QSize in pixels).  None when unreadable."""
    r = QImageReader(path)
    r.setAutoTransform(True)
    if not r.canRead():
        return None
    sz = r.size()
    if want is not None and sz.isValid() and sz.width() > 2 * want.width() and sz.height() > 2 * want.height():
        r.setScaledSize(sz.scaled(want.width() * 2, want.height() * 2, Qt.AspectRatioMode.KeepAspectRatio))
    img = r.read()
    return None if img.isNull() else img


def _paint(p, img, style, rc):
    """Draw img into the rectangle rc (pixels) in one of the styles; rc is already filled with
    the background colour."""
    p.save()
    p.setClipRect(rc)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    iw, ih = img.width(), img.height()
    if style == "stretch":
        p.drawImage(rc, img)
    elif style == "center":
        p.drawImage(QPoint(rc.x() + (rc.width() - iw) // 2, rc.y() + (rc.height() - ih) // 2), img)
    elif style == "tile":
        for y in range(rc.y(), rc.y() + rc.height(), max(ih, 1)):
            for x in range(rc.x(), rc.x() + rc.width(), max(iw, 1)):
                p.drawImage(QPoint(x, y), img)
    else:                                   # fill (cover, cropped) / fit (inside, bars)
        mode = Qt.AspectRatioMode.KeepAspectRatio if style == "fit" else \
            Qt.AspectRatioMode.KeepAspectRatioByExpanding
        sz = QSize(iw, ih).scaled(rc.size(), mode)
        target = QRect(rc.x() + (rc.width() - sz.width()) // 2, rc.y() + (rc.height() - sz.height()) // 2,
                       sz.width(), sz.height())
        p.drawImage(target, img)
    p.restore()


def compose(image, style, color, size, screens):
    """-> QImage of `size` (pixels) for the whole desktop window, or None for "just the colour".
    screens: [QRect] of every monitor inside the window, in pixels."""
    if not image or not os.path.isfile(image):
        return None
    img = read_image(image, size)
    if img is None:
        return None
    out = QImage(size, QImage.Format.Format_RGB32)
    out.fill(QColor(color))
    p = QPainter(out)
    if style == "span" or not screens:
        _paint(p, img, "fill" if style == "span" else style, QRect(QPoint(0, 0), size))
    else:
        for rc in screens:
            _paint(p, img, style, rc)
    p.end()
    return out


def preview(image, style, color, size):
    """A small picture of the wallpaper for the Personalize window."""
    if size.width() <= 0 or size.height() <= 0:
        return QImage()
    out = QImage(size, QImage.Format.Format_RGB32)
    out.fill(QColor(color))
    if image and os.path.isfile(image):
        img = read_image(image, size)
        if img is not None:
            if style in ("center", "tile"):     # these depend on the real size: show them to scale
                img = img.scaled(max(img.width() * size.width() // 1920, 1),
                                 max(img.height() * size.width() // 1920, 1),
                                 Qt.AspectRatioMode.IgnoreAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
            p = QPainter(out)
            _paint(p, img, "fill" if style == "span" else style, QRect(QPoint(0, 0), size))
            p.end()
    return out


def from_xfdesktop(monitor=None):
    """What xfdesktop shows now -> {"image", "style", "color"} (our config group), read from its
    xfconf channel.  With nothing set xfdesktop paints black (its default colour style is
    "transparent" and its default picture does not exist here)."""
    return _xfdesktop(monitor)[0]


def xfdesktop_background(monitor=None):
    """from_xfdesktop(), or None when xfdesktop had nothing of its own: no picture that exists and
    no colour (a fresh account; NFUA OS ships no xfdesktop).  The first start then keeps the
    desktop's default background (config.defaults(): the distro picture when it is installed)."""
    out, had = _xfdesktop(monitor)
    return out if had else None


def _xfdesktop(monitor):
    """-> (config group, whether xfdesktop had a picture or a colour set)."""
    out = {"image": "", "style": "fill", "color": "#000000"}
    env = dict(os.environ, LC_ALL="C")
    try:
        r = subprocess.run(["xfconf-query", "-c", "xfce4-desktop", "-l"], capture_output=True, text=True,
                           timeout=5, env=env)
    except (OSError, subprocess.SubprocessError):
        return out, False
    props = [p.strip() for p in r.stdout.splitlines() if p.strip().startswith("/backdrop/")]
    prefixes = sorted({p.rsplit("/", 1)[0] for p in props if "/workspace0/" in p + "/"})
    if not prefixes:
        return out, False
    pick = next((p for p in prefixes if monitor and ("/monitor%s/" % monitor) in p + "/"), prefixes[0])

    def get(name):
        if pick + "/" + name not in props:
            return None
        try:
            q = subprocess.run(["xfconf-query", "-c", "xfce4-desktop", "-p", pick + "/" + name],
                               capture_output=True, text=True, timeout=5, env=env)
        except (OSError, subprocess.SubprocessError):
            return None
        return q.stdout.strip() if q.returncode == 0 else None

    def number(text, default):
        try:
            return int(float(text.replace(",", ".")))
        except (AttributeError, ValueError):
            return default

    had = False
    style = number(get("image-style"), 5)
    image = get("last-image") or ""
    if style != 0 and image and os.path.isfile(image):
        out["image"] = image
        out["style"] = XFCE_STYLES.get(style, "fill")
        had = True
    color_style = number(get("color-style"), 3)
    rgba = get("rgba1")
    if color_style != 3 and rgba:
        vals = []
        for line in rgba.splitlines():
            try:
                vals.append(float(line.strip().replace(",", ".")))
            except ValueError:
                pass
        if len(vals) >= 3:
            out["color"] = QColor.fromRgbF(*[min(max(v, 0.0), 1.0) for v in vals[:3]]).name()
            had = True
    return out, had
