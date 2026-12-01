"""NFUA program names and the older names a program may still carry on this system.

The repo names only NFUA names (`nfua-keys`, `nfua-alttab` ...). During the move to NFUA OS the
live programs, autostart files and folders can still use their old names; those come from the
library's legacy table and the shell's own table, never from this repo."""
import os

from . import lib  # noqa: F401  (puts nfua_common on the path)
from nfua_common import legacy

_shell = None


def _shell_table():
    """{kind: {new: [old...]}} of the shell's legacy table (empty when there is none)."""
    global _shell
    if _shell is None:
        _shell = {}
        try:
            apps = legacy.apps_dir()
        except Exception:
            apps = None
        if apps:
            for folder in ["nfua-shell"] + legacy.old("folder", "nfua-shell") + legacy.old("name", "nfua-shell"):
                p = os.path.join(apps, folder, "legacy-names.txt")
                if os.path.isfile(p):
                    try:
                        with open(p, encoding="utf-8") as f:
                            _shell = legacy.parse(f.read())
                    except OSError:
                        pass
                    break
    return _shell


def shell_dir():
    """The shell's project folder (apps.toml lives there), or None."""
    try:
        apps = legacy.apps_dir()
    except Exception:
        return None
    for folder in ["nfua-shell"] + legacy.old("folder", "nfua-shell") + legacy.old("name", "nfua-shell"):
        p = os.path.join(apps, folder)
        if os.path.isfile(os.path.join(p, "apps.toml")):
            return p
    return None


def aliases(new):
    """[new, old names...] of a program / file name, new first, no repeats."""
    out = [new]
    for kind in ("name", "folder"):
        for o in legacy.old(kind, new):
            if o not in out:
                out.append(o)
        for o in _shell_table().get(kind, {}).get(new, []):
            if o not in out:
                out.append(o)
    return out


def canonical(name):
    """The NFUA name of a program / folder name (the name itself when it has no newer one)."""
    for kind in ("name", "folder"):
        n = legacy.new_of(kind, name)
        if n and n != name:
            return n
        for new, olds in _shell_table().get(kind, {}).items():
            if name in olds:
                return new
    return name


def reset():
    global _shell
    _shell = None


def _bin_dirs():
    dirs = [d for d in (os.environ.get("PATH") or os.defpath).split(os.pathsep) if d]
    local = os.path.join(os.environ.get("HOME") or os.path.expanduser("~"), ".local", "bin")
    if local not in dirs:
        dirs.append(local)
    return dirs


def command(new):
    """(path or None, how): the command to run for NFUA program NEW as it exists NOW: the
    library's `apps.command` (0.2.1+) when present, else the NFUA name or an older name found on
    PATH or in ~/.local/bin."""
    try:
        from nfua_common import apps
        if hasattr(apps, "command"):
            p = apps.command(new)
            if p and os.path.basename(p) != new:
                return p, "library: older name until its rename"
            return p, "library"
    except ImportError:
        pass
    for n in aliases(new):
        if os.sep in n:
            continue
        for d in _bin_dirs():
            p = os.path.join(d, n)
            if os.path.isfile(p) and os.access(p, os.X_OK):
                return p, ("own lookup" if n == new else "own lookup: older name until its rename")
    return None, "not installed"
