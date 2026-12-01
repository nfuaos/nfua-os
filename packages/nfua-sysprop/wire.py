"""Finding the shared library, and the app's names (no toolkit imports here: run.py and install.py
load this first).

Library order: $NFUA_COMMON; the apps folder's `nfua-common`; else any other folder next to this
repo that holds `nfua_common/__init__.py` (not a `-dev` worktree).

Names: APP is the command, desktop file, window class and socket / lock name; FILES the folder
under ~/.config/nfua, ~/.local/share/nfua and ~/.local/state/nfua. The old names come from the
shell's transition table (nfua_common.apps), never from this file.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-sysprop"
FILES = "sysprop"
CONFIG_APP = "nfua/" + FILES        # nfua_common.config.path / winstate: ~/.config/nfua/sysprop/<file>


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    env = os.environ.get("NFUA_COMMON")
    if _has_lib(env):
        return env
    bases = [os.path.dirname(HERE)]
    if os.path.basename(HERE) != "nfua-sysprop":
        bases.append(os.path.dirname(os.path.realpath(os.path.join(HERE, "..", "nfua-sysprop"))))
    for base in bases:
        cand = os.path.join(base, "nfua-common")
        if _has_lib(cand):
            return cand
    for base in bases:
        try:
            names = sorted(os.listdir(base))
        except OSError:
            continue
        for n in names:
            d = os.path.join(base, n)
            if not n.endswith("-dev") and _has_lib(d):
                return d
    return env or os.path.join(bases[0], "nfua-common")


def setup():
    lib = library_dir()
    if lib not in sys.path:
        sys.path.insert(0, lib)
    os.environ.setdefault("NFUA_COMMON", lib)
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    return lib


def old_names():
    """The app's old names (folder = command = settings folder), from the transition table."""
    from nfua_common import apps
    return apps.names(APP, "folder")[1:]


def command(new):
    """Another app's command (new name first, its old names after), or None when not installed."""
    from nfua_common import apps
    return apps.command(new)


def migrate():
    """Once: copy the old settings, data and state folders to ~/.config/nfua/sysprop,
    ~/.local/share/nfua/sysprop and ~/.local/state/nfua/sysprop (copy, never move; the old copies
    stay until install.py renames them). Returns {kind: result of paths.migrate or None}."""
    from nfua_common import legacy, paths
    out = {}
    for kind in ("config", "data", "state"):
        out[kind] = None
        base = legacy.xdg_base(kind)
        for old in old_names():
            p = os.path.join(base, old)
            if os.path.isdir(p):
                try:
                    out[kind] = paths.migrate(FILES, p, kind=kind)
                except (OSError, RuntimeError):
                    out[kind] = None
                break
    return out


def retire_old_folders(dry=False, stamp=None):
    """install.py: rename each old folder that was copied to the new place to
    `<old>.migrated-<date>` (never deleted). Returns [(old, renamed)]."""
    from nfua_common import legacy, paths
    stamp = stamp or time.strftime("%Y%m%d")
    done = []
    for kind in ("config", "data", "state"):
        base = legacy.xdg_base(kind)
        new = paths.app_dir(kind, FILES)
        src = paths.migrated_from(FILES, kind=kind)
        for old in old_names():
            p = os.path.join(base, old)
            if not os.path.isdir(p) or os.path.islink(p) or not os.path.isdir(new):
                continue
            if not src or os.path.realpath(src) != os.path.realpath(p):
                continue                # only a folder that WAS copied to the new place
            dest = "%s.migrated-%s" % (p, stamp)
            n = 1
            while os.path.lexists(dest):
                n += 1
                dest = "%s.migrated-%s-%d" % (p, stamp, n)
            if not dry:
                os.rename(p, dest)
            done.append((p, dest))
    return done


def restore_old_folders(dry=False):
    """install.py --undo: put back each `<old>.migrated-*` folder (newest) that has no old folder."""
    from nfua_common import legacy
    done = []
    for kind in ("config", "data", "state"):
        base = legacy.xdg_base(kind)
        for old in old_names():
            p = os.path.join(base, old)
            if os.path.lexists(p):
                continue
            try:
                cands = sorted(n for n in os.listdir(base) if n.startswith(old + ".migrated-"))
            except OSError:
                continue
            if not cands:
                continue
            src = os.path.join(base, cands[-1])
            if not dry:
                os.rename(src, p)
            done.append((src, p))
    return done


setup()
