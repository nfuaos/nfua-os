"""The Sharing app's hook (nfua-sharing's explorer_hook.py, API 1), loaded guarded.

It gives the "Give access to" submenu (folders, before Send to) and the Sharing tab of a
folder's Properties (README "Network sharing").  Both appear only when the Sharing app is
INSTALLED (its launcher, nfua-sharing.desktop or its old id, exists in an applications folder) and its hook
loads and has API 1; anything missing or broken means no item and no tab, never an error in
the Explorer or the Desktop.  The hook's buttons start the Sharing app as its own process.

Tests: NFUA_EXPLORER_SHARING_HOOK=<file> loads that file instead (a stand-in hook)."""

import importlib.util
import os

_HOOK = None          # None = not tried yet; False = not available; else the module
API = 1


def _launchers():
    """The Sharing app's launcher ids, new first (nfua_common.apps; its old id until its own move, wave 3)."""
    try:
        from nfua_common import apps
        return tuple(n + ".desktop" for n in apps.names("nfua-sharing", "folder"))
    except Exception:
        return ("nfua-sharing.desktop",)


def _hook_path():
    import sys
    here = os.path.dirname(os.path.realpath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import exwire
        t = exwire.env("SHARING_HOOK")
    except Exception:
        t = os.environ.get("NFUA_EXPLORER_SHARING_HOOK")
    if t:
        return t
    try:
        from nfua_common import apps
        folder = apps.folder("nfua-sharing")
    except Exception:
        folder = None
    return os.path.join(folder or os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
                                               "nfua-sharing"), "explorer_hook.py")


def installed():
    """The Sharing app's launcher is in an applications folder (its install.py puts it there)."""
    home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    dirs = [home] + [d for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    return any(os.path.isfile(os.path.join(d, "applications", n)) for d in dirs for n in _launchers())


def hook():
    """The hook module, or None (not installed, missing, broken, other API)."""
    global _HOOK
    if not _HOOK and not installed():
        return None          # not cached: a later install shows up without restarting the Explorer
    if _HOOK is None:
        _HOOK = False
        try:
            path = _hook_path()
            if os.path.isfile(path):
                spec = importlib.util.spec_from_file_location("nfua_sharing_explorer_hook", path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                if getattr(mod, "API", None) == API and callable(getattr(mod, "add_menu", None)) \
                        and callable(getattr(mod, "sharing_page", None)):
                    _HOOK = mod
        except Exception:
            _HOOK = False
    return _HOOK or None


def reset():
    """Forget the loaded hook (tests; also lets a fresh install be picked up by a new process)."""
    global _HOOK
    _HOOK = None


def add_menu(menu, path, parent=None):
    """"Give access to" for one folder; True when the submenu was added."""
    h = hook()
    if h is None:
        return False
    try:
        return h.add_menu(menu, path, parent) is not None
    except Exception:
        return False


def sharing_page(path, parent=None):
    """The Sharing page widget for one real folder, or None."""
    h = hook()
    if h is None or not path or os.path.islink(path) or not os.path.isdir(path) \
            or os.path.realpath(path) == "/":
        return None
    try:
        return h.sharing_page(path, parent)
    except Exception:
        return None
