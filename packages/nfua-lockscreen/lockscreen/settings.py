"""All settings of the lock screen: one key table for --get / --set / --status, the config file
and the README (Settings > Personalization > Lock screen builds on these; standard library only)."""
import os

from lockscreen import APP, FILES, old_names  # noqa: F401  (APP: other modules import it from here too)
from nfua_common import cli, config, paths  # noqa: E402

KEYS = {
    "background":        cli.Word("blue", ("blue", "wallpaper", "picture", "slideshow"),
                                  "lock picture: built-in blue, the desktop wallpaper, one picture file, a slideshow folder"),
    "picture":           cli.Text("", "picture file for background=picture", max=1000),
    "slideshow_folder":  cli.Text("", "folder of pictures for background=slideshow", max=1000),
    "slideshow_minutes": cli.Int(30, 1, 1440, "minutes between slideshow pictures"),
    "signin_picture":    cli.Bool(True, "show the lock screen background picture (blurred) on the sign-in screen"),
    "clock_24h":         cli.Bool(True, "24-hour clock (off = 12-hour with AM/PM)"),
    "show_date":         cli.Bool(True, "show the date under the clock"),
    "user_picture":      cli.Text("~/.face", "round user picture on the sign-in screen", max=1000),
    "smooth_text":       cli.Bool(True, "smooth text on the lock screen (off = hard pixels)"),
    "show_network":      cli.Bool(True, "network icon at the bottom right"),
    "show_power":        cli.Bool(True, "power button (Shut down, Restart, Sleep when the PC can sleep)"),
    "show_switch_user":  cli.Bool(True, "Other user at the bottom left (switches to the login screen)"),
    "idle_minutes":      cli.Int(10, 0, 720, "lock after this many minutes without input; 0 = never"),
    "signin_idle_seconds": cli.Int(60, 10, 600, "back to the lock view after this long without a key"),
}
DEFAULTS = {k: v.default for k, v in KEYS.items()}
LAYOUT_LABELS = {"us": "ENG", "gb": "ENG", "ua": "УКР", "ru": "РУС", "de": "DEU", "fr": "FRA", "pl": "POL"}

EVDEV_XML = "/usr/share/X11/xkb/rules/evdev.xml"
FALLBACK_LAYOUT_NAMES = {
    "us": "English (US)",
    "gb": "English (UK)",
    "ua": "Ukrainian",
    "ru": "Russian",
    "de": "German",
    "fr": "French",
    "pl": "Polish",
}
_CATALOG_CACHE = {}


def load_layout_catalog(xml_path=None):
    """Parse XKB layout metadata from evdev.xml once and cache by path."""
    import xml.etree.ElementTree as ET

    path = xml_path or EVDEV_XML
    if path in _CATALOG_CACHE:
        return _CATALOG_CACHE[path]
    catalog = {}
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        root = None
    if root is not None:
        for layout in root.findall("./layoutList/layout"):
            cfg = layout.find("configItem")
            if cfg is None:
                continue
            code = (cfg.findtext("name") or "").strip()
            if not code:
                continue
            desc = (cfg.findtext("description") or "").strip()
            short = (cfg.findtext("shortDescription") or "").strip()
            catalog[code] = (desc or code, short or code)
    if not catalog:
        for code, desc in FALLBACK_LAYOUT_NAMES.items():
            catalog[code] = (desc, LAYOUT_LABELS.get(code, code[:3].upper()))
    _CATALOG_CACHE[path] = catalog
    return catalog


def layout_names(xml_path=None):
    """Return {layout_code: display_name} from evdev.xml (cached, fallback if missing)."""
    return {code: desc for code, (desc, _short) in load_layout_catalog(xml_path).items()}


def layout_name(code, xml_path=None):
    """Return the human-readable name for an XKB layout code."""
    code = (code or "").strip()
    if not code:
        return ""
    entry = load_layout_catalog(xml_path).get(code)
    if entry is not None:
        return entry[0]
    return FALLBACK_LAYOUT_NAMES.get(code, code.upper())


def layout_label(code, xml_path=None):
    """Return a short 2-3 letter uppercase badge label for an XKB layout code."""
    code = (code or "").strip()
    if not code:
        return ""
    if code in LAYOUT_LABELS:
        return LAYOUT_LABELS[code]
    entry = load_layout_catalog(xml_path).get(code)
    if entry is not None:
        short = entry[1].strip()
        if short:
            return short[:3].upper()
    return code[:3].upper()


_migrated = set()


def migrate(kinds=("config", "state")):
    """Once per account: copy the old config / state folder to ~/.config/nfua/lockscreen and
    ~/.local/state/nfua/lockscreen (copy, never move: the old folders stay for an older copy and
    the clean-up). Returns {kind: result of paths.migrate or None}. Never raises."""
    out = {}
    for kind in kinds:
        if kind in _migrated:
            continue
        _migrated.add(kind)
        out[kind] = None
        try:
            base = paths.base(kind)
            for old in old_names():
                p = os.path.join(base, old)
                if os.path.isdir(p):
                    out[kind] = paths.migrate(FILES, p, kind=kind)
                    break
        except (OSError, RuntimeError, ValueError) as e:     # RealHome in a test, a failed copy: next start tries again
            _migrated.discard(kind)
            out[kind] = {"done": False, "why": "error: %s" % e}
    return out


def config_dir():
    migrate(("config",))
    return paths.config_dir(FILES)


def path():
    return os.environ.get("NFUA_LOCKSCREEN_CONFIG") or os.path.join(config_dir(), "config.json")


def install_state_file():
    return os.path.join(config_dir(), "install-state.json")


# The distro's lock picture (package nfua-backgrounds, a Recommends; M3 W-DEFAULTS): the packaged copy
# (code under /usr/lib/nfua) shows it for an account whose config.json names no "background" (nor
# "picture") of its own, while the file is there; without the file the built-in blue as before. A
# checkout never uses it, so its defaults stay exactly KEYS'.
DISTRO_PICTURE = "/usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg"
INSTALLED_ROOT = "/usr/lib/nfua/"
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def distro_defaults(root=None, picture=None):
    """{key: value} the package's copy shows instead of KEYS' defaults ({} for a checkout, or when
    the distro picture is not installed)."""
    pic = DISTRO_PICTURE if picture is None else picture
    if (os.path.normpath(root or ROOT) + "/").startswith(INSTALLED_ROOT) and os.path.isfile(pic):
        return {"background": "picture", "picture": pic}
    return {}


def _default_idle_minutes():
    try:
        from nfua_common import session
        if session.is_live():
            return 0
    except ImportError:
        pass
    try:
        pdata, _err = config.read_checked(power_config_path())
        if isinstance(pdata, dict) and "display_off" in pdata:
            return KEYS["idle_minutes"].effective(pdata["display_off"])
    except Exception:  # noqa: BLE001
        pass
    return KEYS["idle_minutes"].default


def load():
    """Effective settings (defaults + file; a broken file = defaults, never a crash)."""
    try:
        data, err = config.read_checked(path())
    except Exception:  # noqa: BLE001
        data, err = {}, "unreadable"
    data = data if isinstance(data, dict) else {}
    base = distro_defaults()
    data = dict(base, **data) if base else dict(data)
    if "idle_minutes" not in data:
        data["idle_minutes"] = _default_idle_minutes()
    eff = cli.effective(KEYS, data)
    return eff


# Power Options owns "Require a password on wakeup" (its key wakeup_password); the daemon reads it
# from that app's settings file at every sleep, so a change there applies at the next sleep.
POWER_FILES = "power"
WAKEUP_KEY = "wakeup_password"


def power_config_path():
    return os.path.join(paths.config_dir(POWER_FILES), "config.json")


def wakeup_password():
    """True = lock before the PC sleeps (Power Options' "Require a password on wakeup"). Only an
    explicit off in Power Options' settings file turns it off: a missing or broken file, a missing
    or bad value, any error reading it = on (fail closed)."""
    try:
        data, _err = config.read_checked(power_config_path())
        return cli.Bool(True).effective(data.get(WAKEUP_KEY, True)) is not False
    except Exception:  # noqa: BLE001
        return True


def state_dir():
    migrate(("state",))
    return paths.state_dir(FILES, create=True)


def cache_dir():
    return paths.cache_dir(FILES, create=True)


def runtime_dir():
    try:
        d = paths.runtime_dir(FILES, create=True)
    except RuntimeError:                                     # no XDG_RUNTIME_DIR (a bare console)
        d = os.path.join("/tmp", "%s-%d" % (APP, os.getuid()))
        os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def ui_socket(display=None):
    disp = (display or os.environ.get("DISPLAY", ":0")).split(".")[0].replace("/", "_")
    return os.path.join(runtime_dir(), "ui%s.sock" % disp)
