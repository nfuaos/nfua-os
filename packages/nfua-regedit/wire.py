"""Finding the shared library, the app's own names and its folders (standard library only: run.py
and install.py load this first).

Library order: $NFUA_COMMON; the apps folder's `nfua-common`; else any other folder next to this
repo that holds `nfua_common/__init__.py` (not a `-dev` worktree).

Names: APP is the command, desktop file, icon, window class, socket / lock name; FILES the folder
under ~/.config/nfua and ~/.local/share/nfua. Legacy names (when the transition table is present)
come from `nfua_common.apps`, never from this file.
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-regedit"
FILES = "regedit"               # ~/.config/nfua/regedit (window state), ~/.local/share/nfua/regedit (undo journal)


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    d = os.environ.get("NFUA_COMMON")
    if _has_lib(d):
        return d
    base = os.path.dirname(HERE)
    cand = os.path.join(base, "nfua-common")
    if _has_lib(cand):
        return cand
    try:
        names = sorted(os.listdir(base))
    except OSError:
        names = []
    for n in names:
        d = os.path.join(base, n)
        if not n.endswith("-dev") and _has_lib(d):
            return d
    return os.environ.get("NFUA_COMMON") or cand


def setup():
    lib = library_dir()
    if lib not in sys.path:
        sys.path.insert(0, lib)
    os.environ.setdefault("NFUA_COMMON", lib)
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    return lib


def env(name, default=None):
    """$NFUA_REGEDIT_<NAME>, else any legacy prefix from the transition table, else DEFAULT."""
    v = os.environ.get("NFUA_REGEDIT_" + name)
    if v is None:
        for old in old_names():
            v = os.environ.get(old.upper() + "_" + name)
            if v is not None:
                break
    return default if v is None else v


def old_names():
    """The app's old names (folder = command = desktop file = old settings folder), from the
    shell's transition table; [] once the table is gone."""
    try:
        from nfua_common import apps
        return [n for n in apps.names(APP, "folder")[1:] if n]
    except Exception:
        return []


def old_socket_paths():
    """The command sockets an older build (old name) would listen on: a window of it that is
    still open is reused instead of starting a second editor (one restart of side by side)."""
    from nfua_common import instance
    return [instance.socket_path(o) for o in old_names()]


def migrate():
    """Once per kind: copy the old settings folder (~/.config/<old>: the window state) and the old
    data folder (~/.local/share/<old>: the undo journal) to the new ones (copy, never move).
    Never stops a start: a failed copy is tried again next time. Returns {kind: result}."""
    from nfua_common import paths
    out = {}
    for kind in ("config", "data"):
        res = {"done": False, "why": "no old"}
        for old in old_names():
            p = os.path.join(paths.base(kind), old)
            if os.path.isdir(p) and not os.path.islink(p):
                try:
                    res = paths.migrate(FILES, p, kind=kind)
                except (OSError, RuntimeError) as e:      # RuntimeError: paths.RealHome inside a test
                    res = {"done": False, "why": "failed: %s" % e}
                break
        out[kind] = res
    return out


setup()
