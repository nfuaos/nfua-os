"""Finding another app's folder and command (0.2.1), the ONE way during the move to new names.

Apps find each other by folder (an import of another app's module, a hosted app's script) and by
command (starting another app). During the rename waves some apps already have their new name
and others not, and the folders move only at the live switch, so every such lookup goes through
here:

    from nfua_common import apps
    apps.folder("nfua-devmgr")              # <apps>/nfua-devmgr, else <apps>/<old folder>, else None
    apps.command("nfua-taskmgr")            # path of nfua-taskmgr, else of the old command, else None
    apps.run_args("nfua-taskmgr", "--x")    # [that path, "--x"], or None when neither is installed

Always give the NEW name (an old name is accepted and turned into the new one first). A program
born under its new name has no old name: the helper looks for the new one only.

Transition table (one source of truth per row): the app rows are the `folder` and `command`
rows of the shell's own `legacy-names.txt` (`<apps>/<shell folder>/legacy-names.txt`, the file
the shell itself reads); the library's own table (`legacy`) adds only its own two folder rows,
which also find the shell's folder. Both files go away in phase 4 of the rename; then every call
here is the plain new-name lookup. A command with no `command` row has the old names of its
`folder` row (the old command was named like the old folder).
"""
import os

from . import legacy

SHELL = "nfua-shell"
KINDS = ("folder", "command", "launcher")
_cache = {}


def shell_table_file(apps_dir=None):
    """`legacy-names.txt` of the shell's folder under <apps> (None when there is none)."""
    shell = legacy.project_folder(SHELL, apps_dir or legacy.apps_dir())
    if shell is None:
        return None
    p = os.path.join(shell, legacy.TABLE_FILE)
    return p if os.path.isfile(p) else None


def _read(path):
    """{"folder": {...}, "command": {...}} of one table file (cached until the file changes)."""
    try:
        st = os.stat(path)
    except OSError:
        return {k: {} for k in KINDS}
    key = (path, st.st_mtime_ns, st.st_size)
    if _cache.get(path, (None,))[0] != key:
        out = {k: {} for k in KINDS}
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    words = line.split("#", 1)[0].split()
                    if len(words) >= 3 and words[0] in out:
                        olds = out[words[0]].setdefault(words[1], [])
                        olds.extend(o for o in words[2:] if o not in olds)
        except (OSError, UnicodeDecodeError):
            pass
        _cache[path] = (key, out)
    return _cache[path][1]


def table(apps_dir=None):
    """The merged app rows: {"folder": {new: [old, ...]}, "command": {new: [old, ...]}}."""
    out = {k: {} for k in KINDS}
    for kind in ("folder", "launcher"):                     # the library's own rows (0.2.25: + launcher)
        for new, olds in legacy.table().get(kind, {}).items():
            out[kind][new] = list(olds)
    p = shell_table_file(apps_dir)
    if p:
        for kind, rows in _read(p).items():
            for new, olds in rows.items():
                have = out[kind].setdefault(new, [])
                have.extend(o for o in olds if o not in have)
    return out


def new_name(name, apps_dir=None, _table=None):
    """NAME's new name (NAME itself when it is new already or has no row)."""
    tb = _table or table(apps_dir)
    for kind in KINDS:
        for new, olds in tb[kind].items():
            if name in olds:
                return new
    return name


def names(new, kind="folder", apps_dir=None):
    """[new name] + its old names of KIND, in the order they are tried."""
    tb = table(apps_dir)
    new = new_name(new, _table=tb)
    olds = tb[kind].get(new)
    if olds is None and kind == "command":
        olds = tb["folder"].get(new, [])
    return [new] + list(olds or [])


def _desktop_dirs(environ=None):
    env = os.environ if environ is None else environ
    home = env.get("HOME") or os.path.expanduser("~")
    data_home = env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    dirs = [data_home] + [d for d in (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(os.pathsep) if d]
    return [os.path.join(d, "applications") for d in dirs]


def launcher_exists(launcher, environ=None):
    """True when <launcher>.desktop is in a user or system applications folder."""
    name = launcher if launcher.endswith(".desktop") else launcher + ".desktop"
    return any(os.path.isfile(os.path.join(d, name)) for d in _desktop_dirs(environ))


def launcher_id(name, environ=None, apps_dir=None):
    """The desktop launcher id to use for NAME (0.2.25, the Explorer's phase 2b): an old id becomes
    its new one when the new .desktop file exists; a new id whose file does not exist yet becomes
    the first old one that does (a pin saved with the new id works before the app's step lands);
    any other id, or no file either way, comes back as given. A ".desktop" suffix is kept as given.
    Rows: kind `launcher` of the shell's legacy-names.txt and the library's own table."""
    if not isinstance(name, str) or not name:
        return name
    suffix = ".desktop" if name.endswith(".desktop") else ""
    base = name[:-len(suffix)] if suffix else name
    rows = table(apps_dir)["launcher"]
    for new, olds in rows.items():
        if base in olds:
            return (new + suffix) if launcher_exists(new, environ) else name
    if base in rows and not launcher_exists(base, environ):
        for old in rows[base]:
            if launcher_exists(old, environ):
                return old + suffix
    return name


def folder(new, apps_dir=None):
    """Path of the app's folder under <apps> (`legacy.apps_dir()`): the new folder if it exists,
    else the first old one that exists, else None."""
    base = apps_dir or legacy.apps_dir()
    for n in names(new, "folder", base):
        p = os.path.join(base, n)
        if os.path.isdir(p):
            return p
    return None


def _bin_dirs(environ):
    home = environ.get("HOME") or os.path.expanduser("~")
    dirs = [d for d in (environ.get("PATH") or os.defpath).split(os.pathsep) if d]
    local = os.path.join(home, ".local", "bin")
    if local not in dirs:
        dirs.append(local)                  # systemd units and autostart may lack it in PATH
    return dirs


def _found(name, dirs):
    if os.sep in name:
        return None
    for d in dirs:
        p = os.path.join(d, name)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def command(new, environ=None, apps_dir=None):
    """Path of the command to run for app NEW: the new command if it is on PATH or in
    ~/.local/bin, else the first old command that is, else None."""
    env = os.environ if environ is None else environ
    dirs = _bin_dirs(env)
    for n in names(new, "command", apps_dir):
        p = _found(n, dirs)
        if p:
            return p
    return None


def run_args(new, *args, environ=None, apps_dir=None):
    """[command(new), *args] for Popen / `restart.launch`, or None when the app is not installed.
    Start it with the session's environment (README "Starting other programs")."""
    c = command(new, environ, apps_dir)
    return None if c is None else [c, *map(str, args)]
