"""The sharing app's names and where the shared library is (standard library only, no Qt).

Every started file (run.py, install.py, the Explorer hook) imports this module first.

    APP  "nfua-sharing"  command, launcher, icon, WM class, socket / lock, env prefix NFUA_SHARING_
    ID   "sharing"       ~/.config/nfua/sharing, ~/.local/share/nfua/sharing, ~/.cache/nfua/sharing

Root-owned names (rename wave 3, `sudo -n python3 install.py --root-rename`): system D-Bus
io.github.nfuaos.Sharing1, polkit io.github.nfuaos.sharing.*, /etc/samba/nfua-sharing.conf,
/var/lib/nfua-sharing, /usr/local/libexec/nfua-sharing. The old bus name and polkit ids, answered
for one release after the rename, are retired (`install.py --retire-old-names`).

The library: $NFUA_COMMON, else `nfua-common` next to this repo's folder, else any folder next to
it that holds a `nfua_common` package (main folder before a `-dev` worktree)."""

import glob
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APPS = os.path.dirname(HERE)

APP = "nfua-sharing"
ID = "sharing"
ENV = "NFUA_SHARING_"
_OLD = None


def library():
    given = os.environ.get("NFUA_COMMON")
    if given and os.path.isdir(os.path.join(given, "nfua_common")):
        return given
    p = os.path.join(APPS, "nfua-common")
    if os.path.isdir(os.path.join(p, "nfua_common")):
        return p
    found = sorted(os.path.dirname(os.path.dirname(f))
                   for f in glob.glob(os.path.join(APPS, "*", "nfua_common", "__init__.py")))
    found.sort(key=lambda d: (d.endswith("-dev"), d))
    if found:
        return found[0]
    return given or p


LIBRARY = library()


def use_library(append=False):
    """Put the library on sys.path: first (our own programs) or last (inside a host: its own wins)."""
    if os.path.isdir(LIBRARY) and LIBRARY not in sys.path:
        if append:
            sys.path.append(LIBRARY)
        else:
            sys.path.insert(0, LIBRARY)
    return LIBRARY


def old_name():
    """The app's legacy name from the transition table, or '' when absent (distro mode)."""
    global _OLD
    if _OLD is None:
        try:
            use_library(append=True)
            from nfua_common import apps
            olds = [n for n in apps.names(APP, "folder")[1:] if n]
            _OLD = olds[0] if olds else ""
        except Exception:
            _OLD = ""
    return _OLD


def old_env():
    old = old_name()
    return (old.upper() + "_") if old else ""


def old_folders():
    old = old_name()
    return (("config", "~/.config/" + old), ("data", "~/.local/share/" + old)) if old else ()


def __getattr__(name):
    if name == "OLD":
        return old_name()
    if name == "OLD_ENV":
        return old_env()
    if name == "OLD_FOLDERS":
        return old_folders()
    raise AttributeError("module %r has no attribute %r" % (__name__, name))


def env(name, default=None, environ=None):
    """$NFUA_SHARING_<NAME>, else the legacy env variable when present, else DEFAULT."""
    e = os.environ if environ is None else environ
    v = e.get(ENV + name)
    if v is None:
        oe = old_env()
        if oe:
            v = e.get(oe + name)
    return default if v is None else v


def env_items(environ=None):
    """Our own variables, new and legacy names (handed to child windows: tests' private paths)."""
    e = os.environ if environ is None else environ
    oe = old_env()
    prefixes = (ENV, oe) if oe else (ENV,)
    return {k: v for k, v in e.items() if k.startswith(prefixes)}


def config_file(name):
    """~/.config/nfua/sharing/NAME; before the first migration (an old folder only), the old file."""
    from nfua_common import paths
    new = paths.config_dir(ID, name)
    folders = old_folders()
    if folders and not os.path.exists(new):
        old = os.path.join(os.path.expanduser(folders[0][1]), name)
        if os.path.exists(old) and not os.path.isdir(paths.config_dir(ID)):
            return old
    return new


def migrate():
    """Copy the old config and data folders to the new ones once (nfua_common.paths.migrate: a copy,
    the old folder stays; install.py renames it later). Never raises: a test harness that guards the
    real home, or a failed copy, just leaves things as they are (the next start tries again).
    Returns {kind: result or error text}."""
    out = {}
    try:
        from nfua_common import paths
    except ImportError as e:
        return {"error": str(e)}
    for kind, old in old_folders():
        try:
            out[kind] = paths.migrate(ID, old, kind=kind)
        except Exception as e:                 # RealHome inside a test, OSError
            out[kind] = "%s: %s" % (type(e).__name__, e)
    return out
