"""Finding the shared library, the app's names and its old names (no toolkit imports here: run.py
loads this first).

Library order: $NFUA_COMMON; the apps folder's `nfua-common`; else any other folder next to
this repo that holds `nfua_common/__init__.py` (not a `-dev` worktree). The last step covers
the time before the live switch gives the library its new folder name, without naming any old
folder here.

Old names (the command, the settings / data folder) come from the shell's transition table through
`nfua_common.apps`, so this repo names none of them, and they stop being recognised when the
table is retired (phase 4).
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-firewall"           # command, desktop file, window class, socket / lock name
FILES = "firewall"              # ~/.config/nfua/firewall, ~/.local/share/nfua/firewall
ENV = "NFUA_FIREWALL_"          # the app's own variables (tests: stand-ins)
HARNESS = ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "NFUA_HIDDEN_PID", "NFUA_COMMON_RESTART_TEST")


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    env_dir = os.environ.get("NFUA_COMMON")
    if _has_lib(env_dir):
        return env_dir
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
    return env_dir or cand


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


def old_harness():
    """Former test-harness variable names from the transition table, if present."""
    try:
        from nfua_common import apps, legacy
        out = []
        for k in ("NFUA_HIDDEN_DISPLAY", "NFUA_HIDDEN_PID", "NFUA_COMMON_RESTART_TEST"):
            out.extend(legacy.old("env", k))
        out.extend(legacy.old("shvar", "NFUA_NO_BUS"))
        for n in apps.names("nfua-shell", "folder")[1:]:
            out.append(n.upper() + "_TEST")
        return tuple(dict.fromkeys(out))
    except Exception:
        return ()


def env(name, default=None):
    """The app's own variable NAME (e.g. "BUS_ADDRESS"): $NFUA_FIREWALL_<NAME>."""
    v = os.environ.get(ENV + name)
    return default if v is None else v


def harness_markers(environ=None):
    """The test-harness variables that are set."""
    e = os.environ if environ is None else environ
    return [k for k in HARNESS + OLD_HARNESS if e.get(k)]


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
OLD_HARNESS = old_harness()

if __name__ == "__main__":          # `python3 wire.py --command NEW`: the command to run for app NEW
    if sys.argv[1:2] == ["--command"] and len(sys.argv) == 3:
        from nfua_common import apps
        print(apps.command(sys.argv[2]) or "")
        sys.exit(0)
    sys.exit("usage: wire.py --command nfua-<app>")
