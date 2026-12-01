"""No Qt: the paths every started file of the file dialog needs (the library's ONE way, the
Explorer's folder), the app's names and the socket path. Import this first and call setup().

Names (rebrand phase 4, wave 1): the app is `nfua-filedialog` (command, launcher, user unit,
window class, socket, lock), its settings live in ~/.config/nfua/filedialog, and the portal
backend's bus name is `org.freedesktop.impl.portal.desktop.nfua`. Since audit H-29 (2026-11-26) the
backend owns only that name and `run.py` asks only the new socket; any legacy portal id / bus name
are looked up via `nfua_common.apps` only so install.py can retire files an earlier install wrote
under them (OLD_* below, None when no transition table is present), and any legacy settings folder
is copied once (migrate_config)."""
import os
import sys

APP = "nfua-filedialog"
CONFIG_APP = "filedialog"                       # nfua_common.paths: ~/.config/nfua/filedialog
HERE = os.path.dirname(os.path.realpath(__file__))
APPS = os.path.dirname(HERE)


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    """The checkout of the library to put on sys.path, or None (use the installed one)."""
    env = os.environ.get("NFUA_COMMON")
    if _has_lib(env):
        return env
    beside = os.path.join(APPS, "nfua-common")
    if _has_lib(beside):
        return beside
    return None


def setup():
    lib = library_dir()
    if lib:
        if lib not in sys.path:
            sys.path.insert(0, lib)
        os.environ.setdefault("NFUA_COMMON", lib)
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    return lib


LIB = setup()


def _explorer():
    """The Explorer's folder ($NFUA_FILEDIALOG_EXPLORER for tests), found like every other app's
    folder (nfua_common.apps)."""
    v = os.environ.get("NFUA_FILEDIALOG_EXPLORER")
    if v:
        return v
    try:
        from nfua_common import apps
        return apps.folder("nfua-explorer") or os.path.join(APPS, "nfua-explorer")
    except ImportError:
        return os.path.join(APPS, "nfua-explorer")


EXPLORER = _explorer()
PORTAL_ID = "nfua"                               # <id>.portal and the FileChooser preference
BUS_NAME = os.environ.get("NFUA_FILEDIALOG_BUS_NAME") or "org.freedesktop.impl.portal.desktop.nfua"


def _legacy_names():
    """Legacy names from nfua_common.apps (all None when no transition table is present).

    Never owned or written any more (H-29); install.py moves files an earlier install wrote under
    them to its backup folder.
    """
    try:
        from nfua_common import apps
    except ImportError:
        return None, None, None
    olds = [n for n in apps.names(APP, kind="folder")[1:] if n != APP]
    old_app = olds[0] if olds else None
    old_pid = (old_app[:-len(CONFIG_APP)]
               if old_app and old_app.endswith(CONFIG_APP) and len(old_app) > len(CONFIG_APP)
               else None)
    old_bus = ("org.freedesktop.impl.portal.desktop." + old_pid) if old_pid else None
    return old_app, old_pid, old_bus


OLD_APP, OLD_PORTAL_ID, OLD_BUS_NAME = _legacy_names()
OBJECT_PATH = "/org/freedesktop/portal/desktop"
IFACE = "org.freedesktop.impl.portal.FileChooser"
REQ_IFACE = "org.freedesktop.impl.portal.Request"
VERSION = 4


def explorer_on_path():
    if EXPLORER not in sys.path:
        sys.path.append(EXPLORER)
    return EXPLORER


def old_config_dir():
    """The settings folder of the legacy name, or None when no transition table is active."""
    if not OLD_APP:
        return None
    from nfua_common import config
    return os.path.join(config.config_home(), OLD_APP)


def migrate_config():
    """Once: copy the legacy settings folder to ~/.config/nfua/filedialog (copy, never move; the
    old folder is renamed by install.py). Nothing when $NFUA_FILEDIALOG_CONFIG is set or no
    legacy name is configured."""
    if os.environ.get("NFUA_FILEDIALOG_CONFIG"):
        return {"done": False, "why": "config file from the environment"}
    old = old_config_dir()
    if not old:
        return {"done": False, "why": "no legacy name"}
    from nfua_common import paths
    try:
        return paths.migrate(CONFIG_APP, old)
    except OSError as e:
        return {"done": False, "why": "copy failed: %s" % e}


def config_file():
    """The dialog's settings file: $NFUA_FILEDIALOG_CONFIG (tests), else
    ~/.config/nfua/filedialog/config.json (any legacy folder copied there the first time)."""
    v = os.environ.get("NFUA_FILEDIALOG_CONFIG")
    if v:
        return v
    from nfua_common import automation, paths
    new = paths.config_dir(CONFIG_APP, "config.json")
    if automation.in_environ():
        # an automation session only reads: no copy is made, the old file is read until then
        old_dir = old_config_dir()
        old = os.path.join(old_dir, "config.json") if old_dir else None
        return old if old and not os.path.lexists(os.path.dirname(new)) and os.path.exists(old) else new
    migrate_config()
    return new


def socket_paths():
    """[the command socket] (the old name's socket is no longer asked: H-29)."""
    from nfua_common import instance
    return [instance.socket_path(APP)]


def ask(message):
    """The running backend's answer; None = none runs."""
    from nfua_common import instance
    for p in socket_paths():
        r = instance.ask(p, message)
        if r is not None:
            return r
    return None


def keys():
    """The settings table of --status / --get / --set (nfua_common.cli), shared by run.py and the
    backend. (The backend must not `import run`: the Explorer's folder, on sys.path in the
    backend, has a run.py of its own.)"""
    from nfua_common import cli
    return {
        "idle_minutes": cli.Int(30, 0, 1440, "quit the resident backend after this many minutes with no dialog open (0 = stay)"),
        "view": cli.Word("details", ("xlarge", "large", "medium", "small", "list", "details"), "view of the next dialog"),
        "save_collapsed": cli.Bool(False, "Save As opens with Hide Folders"),
    }
