"""Stand-in for the lock screen's settings module (see __init__.py): the greeter has no per-user
lock-screen settings. Its own settings are in /usr/local/share/nfua-greeter/nfua-greeter.conf (greeter/conf.py),
turned into a LockView cfg dict there."""

DEFAULTS = {
    "background": "blue", "picture": "", "slideshow_folder": "", "slideshow_minutes": 30,
    "signin_picture": True, "clock_24h": True, "show_date": True, "user_picture": "",
    "smooth_text": True, "show_network": False, "show_power": True, "show_switch_user": False,
    "idle_minutes": 0, "signin_idle_seconds": 60,
}
LAYOUT_LABELS = {"us": "ENG", "gb": "ENG", "ua": "УКР", "ru": "РУС", "de": "DEU", "fr": "FRA", "pl": "POL"}


def load():
    return dict(DEFAULTS)


def path():
    return "/nonexistent/nfua-greeter-has-no-lockscreen-settings"


def cache_dir():
    """The greeter's own cache folder (fontconfig file, picture cache): the drawing code puts its
    default picture there. Same folder as greeter.cache_dir()."""
    import os
    from lockscreen import APP
    d = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"), APP)
    os.makedirs(d, exist_ok=True)
    return d


def runtime_dir():
    raise RuntimeError("the greeter has no lock screen runtime folder (saver mode only)")


def ui_socket():
    raise RuntimeError("the greeter has no lock screen socket (saver mode only)")
