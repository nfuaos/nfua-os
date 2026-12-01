"""Shared names of the OSD: the library path, the socket, the settings keys (standard library
only, so the front end can load it without Qt).

The library: $NFUA_COMMON (if valid), else `nfua-common` next to this repo (if `nfua_common/__init__.py`
exists there), else Python's installed `nfua_common` package."""

import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APPS = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def _library():
    given = os.environ.get("NFUA_COMMON")
    if _has_lib(given):
        return given
    p = os.path.join(APPS, "nfua-common")
    if _has_lib(p):
        return p
    return None


LIBRARY = _library()
if LIBRARY and LIBRARY not in sys.path:
    sys.path.insert(1, LIBRARY)

from nfua_common import apps, cli, config, instance, paths  # noqa: E402

APP = "nfua-osd"
CONFIG_APP = "osd"                        # ~/.config/nfua/osd
_olds = [n for n in apps.names(APP, "command") if n != APP]
OLD_APP = _olds[0] if _olds else None
SOCK = instance.socket_path(APP)          # $XDG_RUNTIME_DIR/nfua-osd-UID.sock or $NFUA_OSD_SERVER
# A panel of the old build still running (until its restart after the update) listens here; the
# new panel asks it to quit when it starts, so there is never more than one. None in tests that
# name their own socket.
OLD_SOCK = None if not OLD_APP or os.environ.get(instance.env_name(APP, "SERVER")) else \
    os.path.join(instance.runtime_dir(), "%s-%d.sock" % (OLD_APP, os.getuid()))
POSITIONS = ("top-left", "top-center", "top-right", "bottom-left", "bottom-right")

KEYS = {
    "enabled": cli.Bool(True, "show the panel (off: the volume keys still change the volume, "
                              "nothing is shown)"),
    "timeout": cli.Int(3000, 1000, 30000, "milliseconds the panel stays after the last change "
                                          "(it never goes while the pointer is on it)"),
    "step": cli.Int(2, 1, 20, "volume step of the keys in percent (classic: 2)"),
    "show_media": cli.Bool(True, "the wider panel with the playing media's title, artist and "
                                 "previous / play-pause / next (MPRIS) when a player has something"),
    "brightness_step": cli.Int(10, 1, 50, "brightness step of `brightness up|down` (the "
                                          "laptop keys) in percent"),
    "brightness_device": cli.Text("auto", "what the brightness keys and plain `brightness N` "
                                          "change: auto (the laptop panel, else nothing: only "
                                          "shown) or an id from --get-brightness, e.g. "
                                          "backlight:intel_backlight or ddc:5", max=80, empty=False),
    "screen_off_command": cli.Text("", "what `nfua-osd screen-off` runs instead of DPMS force "
                                       "off (a command line; empty: `xset dpms force off`)",
                                   max=300),
    "nightlight_strength": cli.Int(50, 0, 100, "night light strength (0 = 6500 K, 100 = 2000 K)"),
    "nightlight_schedule": cli.Word("off", ("off", "hours", "sunset"), "night light schedule: "
                                    "off (only on / off now), hours (from -> to) or sunset "
                                    "(sunset -> sunrise at nightlight_lat / nightlight_lon; "
                                    "empty: the hours)"),
    "nightlight_from": cli.Text("21:00", "night light starts (HH:MM, schedule hours)", max=5),
    "nightlight_to": cli.Text("07:00", "night light ends (HH:MM, schedule hours)", max=5),
    "nightlight_lat": cli.Text("", "latitude for sunset / sunrise (e.g. 50.45; empty: hours)", max=12),
    "nightlight_lon": cli.Text("", "longitude for sunset / sunrise (e.g. 30.52)", max=12),
    "nightlight_fade_ms": cli.Int(2000, 0, 600000, "night light fade in milliseconds"),
    "airplane_key": cli.Word("auto", ("auto", "toggle", "show"), "what the airplane mode key "
                             "(XF86RFKill) does: auto (only show the state when the kernel's "
                             "rfkill input handler toggles the radios itself, else toggle), "
                             "toggle, show"),
    "position": cli.Word("top-left", POSITIONS, "corner of the work area (classic: top-left)"),
}


_migrated = []


def old_config():
    """The old settings folder, $XDG_CONFIG_HOME/<old name> (copied once to the new folder)."""
    return os.path.join(config.config_home(), OLD_APP) if OLD_APP else None


def migrate():
    """Copy the old settings folder to ~/.config/nfua/osd once (never moves or deletes it).
    Returns paths.migrate's answer, or None when a test names its own settings file."""
    if os.environ.get(config.env_name(APP, "CONFIG")):
        return None
    old = old_config()
    if not old:
        return None
    if not _migrated:
        try:
            _migrated.append(paths.migrate(CONFIG_APP, old))
        except (OSError, paths.RealHome) as e:
            print("%s: settings not moved yet: %s" % (APP, e), file=sys.stderr)
            return None
    return _migrated[0]


def config_file():
    """`$NFUA_OSD_CONFIG` when set, else ~/.config/nfua/osd/config.json (the old folder is
    copied there the first time)."""
    given = os.environ.get(config.env_name(APP, "CONFIG"))
    if given:
        return given
    migrate()
    return paths.config_dir(CONFIG_APP, "config.json")


def quit_old(timeout=2.0):
    """Ask a panel of the old build to quit; True when one answered."""
    return bool(OLD_SOCK) and instance.ask(OLD_SOCK, "QUIT", timeout=timeout) is not None


def settings(data=None):
    return cli.effective(KEYS, config.read(config_file()) if data is None else data)
