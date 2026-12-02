"""Outside hooks of the desktop (2026-11-19): `desktop.py --get KEY` / `--set KEY VALUE |
KEY=VALUE ...` for the background keys Settings > Personalisation > Background writes.  No Qt
(the light front end loads this).  Named deskhooks: the Explorer, loaded into the same
process, has its own hooks.py.  Keys are the dotted paths inside config.json; `nest()` turns
them back into the nested groups config.set_keys / DesktopView.change take."""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import wire  # noqa: E402
wire.setup()

from nfua_common import cli  # noqa: E402

import config as C  # noqa: E402

MODES = ("", "picture", "color", "slideshow")
STYLES = ("fill", "fit", "stretch", "center", "tile", "span")
HUE_SHIFT_MODES = ("off", "slow", "medium", "fast")


def _folder(v):
    if not isinstance(v, str) or "\n" in v or "\0" in v or len(v) > 4096:
        raise cli.Bad("needs a folder path (or \"\" for none)")
    p = v.strip()
    if not p:
        return ""
    p = os.path.abspath(os.path.expanduser(p))
    if not os.path.isdir(p):
        raise cli.Bad("no such folder: %s" % p)
    return p


PICTURE_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".jxl", ".avif", ".heic",
               ".svg", ".ppm", ".pgm", ".xpm")


def _image(v):
    if not isinstance(v, str) or "\n" in v or "\0" in v or len(v) > 4096:
        raise cli.Bad("needs a picture file (or \"\" for none)")
    p = v.strip()
    if not p:
        return ""
    p = os.path.abspath(os.path.expanduser(p))
    if not os.path.isfile(p):
        raise cli.Bad("no such file: %s" % p)
    if not p.lower().endswith(PICTURE_EXT):
        raise cli.Bad("not a picture: %s" % p)
    return p


def _color(v):
    t = v.strip() if isinstance(v, str) else ""
    h = t[1:] if t.startswith("#") else ""
    if len(h) != 6 or any(c not in "0123456789abcdefABCDEF" for c in h):
        raise cli.Bad("needs a colour #rrggbb")
    return "#" + h.lower()


def _margin(v):
    if isinstance(v, str):
        try:
            v = json.loads(v) if v.strip().startswith("[") else [float(x) for x in v.split(",")]
        except ValueError:
            raise cli.Bad("needs LEFT,TOP in logical px")
    if not (isinstance(v, list) and len(v) == 2 and all(isinstance(n, (int, float)) and not isinstance(n, bool)
                                                         and 0 <= n <= 1000 for n in v)):
        raise cli.Bad("needs LEFT,TOP in logical px (0..1000)")
    return [int(n) if float(n).is_integer() else float(n) for n in v]


KEYS = {
    "wallpaper.mode": cli.Word("", MODES, "Background: picture, color, slideshow (\"\" = picture when "
                                          "wallpaper.image is set, else colour)"),
    "wallpaper.style": cli.Word("fill", STYLES, "Fit of the picture / the slideshow's pictures"),
    "wallpaper.slideshow.folder": cli.Custom("", _folder, "Slideshow: folder of pictures (subfolders too)",
                                             takes="folder path or \"\""),
    "wallpaper.slideshow.interval_min": cli.Int(30, 1, 1440, "Slideshow: minutes per picture"),
    "wallpaper.slideshow.shuffle": cli.Bool(False, "Slideshow: random order"),
    # the look keys NFUA Studio's presets read and write (2026-11-19)
    "wallpaper.image": cli.Custom("", _image, "Background picture (\"\" = none; not set = the distro picture "
                                              "when nfua-backgrounds is installed); setting it chooses "
                                              "Background = Picture", takes="picture file path or \"\""),
    "wallpaper.color": cli.Custom("#000000", _color, "Background colour (around / behind the picture)",
                                  takes="#rrggbb"),
    "wallpaper_hue_shift": cli.Word("off", HUE_SHIFT_MODES,
                                    "Ambient wallpaper hue shift (off, slow ~5 min, medium ~2 min, fast ~1 min)"),
    "icon_size": cli.Num(48, 8, 512, "Desktop icon size in logical px (32 small, 48 medium, 96 large)"),
    "label.font": cli.Text("", "Font of the icon names (\"\" = the shell's interface font)", max=100),
    "label.size_pt": cli.Num(9.375, 4, 40, "Size of the icon names in points"),
    "label.smooth": cli.Bool(True, "Icon names antialiased"),
    "label.shadow": cli.Bool(True, "Icon names with a soft shadow"),
    "label.lines": cli.Int(2, 1, 6, "Most lines of an unselected icon name"),
    "label.line_height": cli.Num(16, 6, 80, "Line height of icon names, logical px"),
    "label.letter_spacing": cli.Num(0, -5, 20, "Extra px between letters of icon names"),
    # a command run by a middle click on the empty desktop ("" = nothing); default the Performance
    # Presets wheel (config.DEFAULTS); its user installer sets the same and puts the old value back on --undo
    "middle_click": cli.Text("nfua-presets --wheel", "Command a middle click on the empty desktop runs "
                                                     "(\"\" = nothing)", max=1000),
    "margin": cli.Custom([0, 0], _margin, "Free space at the left / top screen edge, logical px",
                         takes="LEFT,TOP or [left, top]"),
}


def flatten(cfg):
    """{dotted key: value} of KEYS from a settings dict (missing ones left out: defaults apply)."""
    out = {}
    for k in KEYS:
        cur = cfg
        for part in k.split("."):
            if not isinstance(cur, dict) or part not in cur:
                cur = None
                break
            cur = cur[part]
        if cur is not None:
            out[k] = cur
    return out


def nest(values):
    """{dotted key: value} -> nested groups for config.set_keys."""
    out = {}
    for k, v in values.items():
        parts = k.split(".")
        cur = out
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
        cur[parts[-1]] = v
    return out


def changes_of(values, current):
    """{dotted key: checked value} -> the nested changes to apply in one go.  A picture set
    here is choosing Background = Picture (or Solid colour for ""), as in the desktop's own
    window, and goes to the front of the recent pictures."""
    ch = nest(values)
    wp = ch.get("wallpaper")
    if isinstance(wp, dict) and "image" in wp and "mode" not in wp:
        wp["mode"] = "picture" if wp["image"] else "color"
    img = wp.get("image") if isinstance(wp, dict) else None
    if img:
        hist = [img] + [p for p in (current.get("wallpaper_history") or []) if p != img]
        ch["wallpaper_history"] = hist[:5]
    return ch


def file_settings():
    """The settings in the file (nested; the library reads dotted keys from nested groups),
    for --status / --get with no desktop running."""
    settings, _err = C.load()
    return settings


def write_many(values):
    """No desktop running: write the keys into config.json (a running one watches the file)."""
    C.set_keys(changes_of(values, C.load()[0]))
