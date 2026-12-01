"""Where nfua_common is, the socket and settings paths, and the keys other programs may change.

No toolkit imports: the light run.py loads this to hand a picture over without starting Qt.
Not exposed on purpose: geometry, maximized (window state the viewer writes itself).
`targets` (the Move / Copy-to folders, newest first, at most 9) is a checked list of absolute folder paths."""

import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    """The folder that holds the package `nfua_common`: $NFUA_COMMON (if valid), else `nfua-common`
    next to this one, else None (use Python's installed `nfua_common`)."""
    env = os.environ.get("NFUA_COMMON")
    if _has_lib(env):
        return env
    cand = os.path.join(os.path.dirname(HERE), "nfua-common")
    if _has_lib(cand):
        return cand
    return None


_lib = library_dir()
if _lib and _lib not in sys.path:
    sys.path.insert(0, _lib)

from nfua_common import apps, cli, instance, legacy, paths  # noqa: E402

APP = "nfua-photoviewer"
UNIT = "nfua-photoviewer-bg"                       # the fixed unit name of run.py --restart
SOCK = instance.socket_path(APP)                   # $NFUA_PHOTOVIEWER_SERVER overrides (tests)


def _old_folder(app):
    olds = [n for n in apps.names(app, "folder", apps_dir=os.environ.get(legacy.APPS_ENV)) if n != app]
    return olds[0] if olds else None


OLD_APP = _old_folder(APP)
OLD_UNIT = (OLD_APP + "-bg") if OLD_APP else None
_OLD_EXPLORER = _old_folder("nfua-explorer")
OLD_EXPLORER_CONFIG = os.path.join(os.path.expanduser("~"), ".config", _OLD_EXPLORER, "config.json") if _OLD_EXPLORER else None
OLD_SOCK = instance.socket_path(OLD_APP) if OLD_APP else None  # a copy still running under the legacy name quits too
OLD_CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".config", OLD_APP) if OLD_APP else None
CONFIG = os.environ.get("NFUA_PHOTOVIEWER_CONFIG") or paths.config_dir("photoviewer", "config.json")


def migrate():
    """Once, at the start: the settings folder of the legacy name is COPIED to the new place (the
    old one stays). Not when no legacy name is configured or a test overrides the settings file."""
    if not OLD_CONFIG_DIR or os.environ.get("NFUA_PHOTOVIEWER_CONFIG"):
        return None
    return paths.migrate("photoviewer", OLD_CONFIG_DIR)

DEFAULTS = {"info_panel": False, "filmstrip": False, "show_videos": True, "targets": [], "keep_zoom": False,
            "smooth_zoom": True, "geometry": None, "maximized": False, "slideshow_speed": 4000, "shuffle": False,
            "loop": True, "transparency": "checker", "resident": True, "ask_lossy": True}

MAX_TARGETS = 9                                    # the Move / Copy menu has number keys 1-9


def _targets(value):
    """A JSON list text (--set) or the stored list: absolute folder paths, normalised, no duplicates, at most 9.
    The folders need not exist now (a drive may be unmounted; the menu greys missing ones out)."""
    import json
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError("needs a JSON list of absolute folder paths") from None
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise ValueError("needs a JSON list of absolute folder paths")
    out = []
    for x in value:
        if not x or any(ord(c) < 32 for c in x) or not os.path.isabs(x):
            raise ValueError("not an absolute folder path: %r" % x[:80])
        p = os.path.normpath(x)
        if p not in out:
            out.append(p)
    if len(out) > MAX_TARGETS:
        raise ValueError("at most %d folders" % MAX_TARGETS)
    return out


KEYS = {
    "targets": cli.Custom([], _targets, "Move / Copy to: remembered folders, newest first",
                          "a JSON list of absolute folder paths (at most 9)"),
    "transparency": cli.Word("checker", ("checker", "dark", "light"), "background behind transparent pictures"),
    "keep_zoom": cli.Bool(False, "keep the zoom when changing pictures"),
    "smooth_zoom": cli.Bool(True, "animated zooming"),
    "info_panel": cli.Bool(False, "side info panel"),
    "filmstrip": cli.Bool(False, "thumbnail strip"),
    "show_videos": cli.Bool(True, "include video clips in the folder"),
    "shuffle": cli.Bool(False, "slide show in random order"),
    "loop": cli.Bool(True, "slide show wraps around"),
    "ask_lossy": cli.Bool(True, "warn before a lossy re-save"),
    "resident": cli.Bool(True, "stay loaded in the background after the last window closes"),
    "slideshow_speed": cli.Int(4000, 500, 60000, "slide show delay in milliseconds"),
}
