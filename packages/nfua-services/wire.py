"""Finding the shared library, the app's names and its old names (no toolkit imports here: run.py
loads this first).

Library order: $NFUA_COMMON; the apps folder's `nfua-common`; else any other folder next to
this repo that holds `nfua_common/__init__.py` (not a `-dev` worktree). The last step covers
the time before the live switch gives the library its new folder name, without naming any old
folder here.

Old names (the command, the settings / data folder, the recovery drop-in written before the
move, the shell's own units) come from the shell's transition table through
`nfua_common.apps`, so this repo names none of them, and they stop being recognised when the
table is retired (phase 4).
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-services"           # command, desktop file, window class, socket / lock name
FILES = "services"              # ~/.config/nfua/services, ~/.local/share/nfua/services


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    env = os.environ.get("NFUA_COMMON")
    if _has_lib(env):
        return env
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
    return env or cand


def setup():
    lib = library_dir()
    if lib not in sys.path:
        sys.path.insert(0, lib)
    os.environ.setdefault("NFUA_COMMON", lib)
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    return lib


_OLD = None


def old_names():
    """The app's old names (folder = command = settings / data folder), from the transition table."""
    global _OLD
    if _OLD is None:
        try:
            from nfua_common import apps
            _OLD = [n for n in apps.names(APP, "folder")[1:] if n]
        except Exception:
            _OLD = []
    return list(_OLD)


def unit_names(new):
    """The systemd user unit names app NEW (e.g. "nfua-power") may have: new and old."""
    try:
        from nfua_common import apps
        return [n + ".service" for n in apps.names(new, "folder") if n]
    except Exception:
        return [new + ".service"]


def shell_names():
    """Every folder / command name of the shell's apps, new and old (for "is this one of the
    shell's own jobs"); [] without the table."""
    try:
        from nfua_common import apps
        t = apps.table()
    except Exception:
        return []
    out = set()
    for kind in ("folder", "command"):
        for new, olds in (t.get(kind) or {}).items():
            out.add(new)
            out.update(o for o in olds if o)
    return sorted(out)


def migrate():
    """Once: copy the old settings and data folders to the new places (copy, never move)."""
    from nfua_common import paths
    done = {}
    for kind in ("config", "data"):
        base = paths.base(kind)
        for old in old_names():
            p = os.path.join(base, old)
            if os.path.isdir(p):
                try:
                    done[kind] = paths.migrate(FILES, p, kind=kind)
                except OSError as e:
                    done[kind] = {"done": False, "why": str(e)}
                break
    return done


setup()

if __name__ == "__main__":          # `python3 wire.py --command NEW`: the command to run for app NEW
    if sys.argv[1:2] == ["--command"] and len(sys.argv) == 3:
        from nfua_common import apps
        print(apps.command(sys.argv[2]) or "")
        sys.exit(0)
    sys.exit("usage: wire.py --command nfua-<app>")
