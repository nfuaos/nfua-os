"""Old names during the move to the new names (0.2.0).

The library speaks only its new names. While apps still use the old ones, a sibling package of
this one (the temporary alias package) ships a table `legacy-names.txt` that maps each new name to
the old one(s). This module finds that table by looking at every folder next to `nfua_common`
(it never names the alias), so the whole transition goes away when the alias package is deleted:
then `table()` is empty and every function here is the plain new-name behaviour.

Table format, one row per line, `#` starts a comment:

    KIND   NEW-NAME   OLD-NAME [OLD-NAME ...]

    env      environment variable          NFUA_SHELL_THEME  <old variable>
    config   folder under $XDG_CONFIG_HOME nfua/shell        <old folder>
    state    folder under $XDG_STATE_HOME  nfua/shell        <old folder>
    cache    folder under $XDG_CACHE_HOME  nfua/common       <old folder>
    runtime  folder under $XDG_RUNTIME_DIR nfua/taskbar      <old folder>
    data     folder under $XDG_DATA_HOME   nfua/<app>        <old folder>
    folder   project folder under <apps> nfua-shell        <old folder>
    name     any other name                (theme, command, process, file prefix ...)
    shvar    bash variable of testing/hidden.sh (the alias defines a nameref; the testing-folder
             variable instead names the alias's own testing folder)
    attr     Python attribute the library sets on an object apps read (set under every name)
    launcher a desktop launcher id (.desktop file name without the suffix), 0.2.25: apps.launcher_id

Environment rule: `getenv(NEW)` reads NEW, else the first old name that is set. When both are set
and differ, a process that imported the alias package (it calls `prefer_old()`) takes the old
one: an app that was not moved yet changes only the old name in its tests. A moved app that
changes such a variable while unmoved code runs in the same process uses `setenv`, which sets both.
Names a harness mirrored (same value in both at import) are tracked: the one changed since import
counts, so a test may set or remove either name alone.

Folder rule (`xdg_dir`): the new folder once it exists; before that an old folder that exists (it
holds the user's settings, and apps that are not moved yet read it directly); when none exists
(a brand-new user, 0.2.41: until 0.2.40 the first old name, so a fresh account got the old
folders) and with no table the new one.
"""
import os

KINDS = ("env", "config", "state", "cache", "runtime", "data", "folder", "name", "shvar", "attr", "launcher")
TABLE_FILE = "legacy-names.txt"
_table = None
_prefer_old = False


def root():
    """The folder that holds `nfua_common` (and, during the move, the alias package)."""
    return os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


DATA_TABLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", TABLE_FILE)


def table_files():
    """The library's own table (`nfua_common/data/legacy-names.txt`, 0.2.28: it no longer lives in the
    alias package) and every `legacy-names.txt` in a package folder next to this one, sorted."""
    r, out = root(), ([DATA_TABLE] if os.path.isfile(DATA_TABLE) else [])
    try:
        names = sorted(os.listdir(r))
    except OSError:
        return out
    for n in names:
        p = os.path.join(r, n, TABLE_FILE)
        if os.path.isfile(p):
            out.append(p)
    return out


def parse(text):
    """{kind: {new: [old, ...]}} from table text (bad rows are skipped)."""
    t = {k: {} for k in KINDS}
    for line in text.splitlines():
        line = line.split("#", 1)[0].split()
        if len(line) < 3 or line[0] not in t:
            continue
        olds = t[line[0]].setdefault(line[1], [])
        olds.extend(o for o in line[2:] if o not in olds)
    return t


def table(reload=False):
    """The merged table of all `table_files()` (cached; empty kinds when there is none)."""
    global _table
    if _table is None or reload:
        text = ""
        for p in table_files():
            try:
                with open(p, encoding="utf-8") as f:
                    text += f.read() + "\n"
            except OSError:
                pass
        _table = parse(text)
    return _table


def active():
    """True while a legacy table exists (the move is not finished)."""
    return any(table().values())


def old(kind, new):
    """The old names of NEW (a list, empty when it has none)."""
    return list(table().get(kind, {}).get(new, ()))


def new_of(kind, name):
    """The new name whose old names include NAME (None when it is not an old name)."""
    for n, olds in table().get(kind, {}).items():
        if name in olds:
            return n
    return None


def all_names(kind, new):
    """[NEW] + its old names."""
    return [new] + old(kind, new)


def prefer_old(on=True):
    """Called by the alias package on import: old environment names win over new ones."""
    global _prefer_old
    _prefer_old = bool(on)


def prefers_old():
    return _prefer_old


# ----------------------------------------------------------------------------- environment
def _snapshot():
    """At import: the groups whose new and old names held the same value (a harness mirrors
    them). In such a group the name changed since then is the one that counts, so a test may
    change or remove either name alone (os.environ only)."""
    out = {}
    for new, olds in table().get("env", {}).items():
        v = os.environ.get(new)
        set_olds = [o for o in olds if o in os.environ]
        if v is not None and set_olds and all(os.environ[o] == v for o in set_olds):
            out[new] = (v, set_olds)
    return out


def getenv(name, default=None, environ=None):
    """The value of NAME (a new name), with its old names as fallback; see the module text."""
    env = os.environ if environ is None else environ
    newv = env.get(name)
    if environ is None or environ is os.environ:
        snap = _mirrored.get(name)
        if snap is not None:
            v0, set_olds = snap
            new_changed = newv != v0
            changed_olds = [o for o in set_olds if env.get(o) != v0]
            if new_changed and not changed_olds:
                return default if newv is None else newv
            if changed_olds and not new_changed:
                v = env.get(changed_olds[0])
                return default if v is None else v
    oldv = None
    for o in old("env", name):
        if o in env:
            oldv = env[o]
            break
    if newv is None and oldv is None:
        return default
    if newv is None:
        return oldv
    if oldv is None or oldv == newv:
        return newv
    return oldv if _prefer_old else newv


def hasenv(name, environ=None):
    """NAME or one of its old names is set (even to "")."""
    return getenv(name, None, environ) is not None


MIRROR = "NFUA_LEGACY_MIRROR"      # "1": a harness called through the alias's old names


def mirroring(environ=None):
    """True when old environment names are written too: in a process that imported the alias
    package, or in a harness the alias called (it sets $NFUA_LEGACY_MIRROR=1). A program that
    uses only the new names never writes the old ones, so a test of it that removes a new name
    leaves no old copy behind for its children."""
    env = os.environ if environ is None else environ
    return _prefer_old or env.get(MIRROR) == "1"


def setenv(name, value, environ=None):
    """Set NAME (and its old names while `mirroring()`); value None = remove NAME and every old
    name."""
    env = os.environ if environ is None else environ
    names = all_names("env", name) if (value is None or mirroring()) else [name]
    for n in names:
        if value is None:
            env.pop(n, None)
        else:
            env[n] = value
    if env is os.environ:
        # a mirrored group set here counts like one mirrored at import: a test that later
        # changes or removes only an OLD name of the group is obeyed
        if value is not None and len(names) > 1:
            _mirrored[name] = (value, names[1:])
        else:
            _mirrored.pop(name, None)


def setdefault(name, value, environ=None):
    """Like dict.setdefault for NAME and its old names: when one of them is set already, all of
    them get that value (old one first when old names win); else all get VALUE. Returns it."""
    env = os.environ if environ is None else environ
    have = getenv(name, None, env)
    setenv(name, value if have is None else have, env)
    return env[name]


def mirror_env(env, explicit=()):
    """For a harness the alias called (`mirroring()`): give every new name in ENV (a dict,
    changed in place and returned) its old names with the same value. A name in EXPLICIT (given by the caller, e.g. `--env OLD=V`) wins over the
    harness's own value for the whole group: an explicit old name also sets the new one."""
    explicit = set(explicit)
    for new, olds in table().get("env", {}).items():
        group = [new] + olds
        given = [n for n in group if n in explicit and n in env]
        if given:
            value = env[given[0]]
            for n in group:
                if n not in explicit:
                    env[n] = value
        elif new in env:
            for o in olds:
                env[o] = env[new]
    return env


# ----------------------------------------------------------------------------- folders
_XDG = {
    "config": ("XDG_CONFIG_HOME", ".config"),
    "state": ("XDG_STATE_HOME", ".local/state"),
    "cache": ("XDG_CACHE_HOME", ".cache"),
    "data": ("XDG_DATA_HOME", ".local/share"),
}


def xdg_base(kind, environ=None):
    """$XDG_<KIND>_HOME or its default under HOME; for "runtime" $XDG_RUNTIME_DIR (or None)."""
    env = os.environ if environ is None else environ
    if kind == "runtime":
        return env.get("XDG_RUNTIME_DIR") or None
    var, rel = _XDG[kind]
    return env.get(var) or os.path.join(env.get("HOME") or os.path.expanduser("~"), rel)


def xdg_dir(kind, rel, environ=None):
    """The folder for REL (e.g. "nfua/shell") under the XDG base of KIND, following the folder
    rule of the module text: the new folder, an old one only while it exists and the new one does
    not (0.2.41: never an old name that does not exist). Creates nothing."""
    base = xdg_base(kind, environ)
    if base is None:
        return None
    new = os.path.join(base, rel)
    olds = [os.path.join(base, o) for o in old(kind, rel)]
    if os.path.isdir(new) or not olds:
        return new
    for o in olds:
        if os.path.isdir(o):
            return o
    return new                       # 0.2.41: a fresh user gets the new folder (was olds[0])


APPS_ENV = "NFUA_APPS_DIR"
INSTALLED_APPS_DIR = "/usr/lib/nfua"     # 0.2.15: apps of an installed system (/usr/lib/nfua/nfua-<app>)
_PACKAGE_DIRS = ("dist-packages", "site-packages")


def installed(lib_root=None):
    """True when this library was loaded from an installed package (python3-nfua-common in
    /usr/lib/python3/dist-packages), not from a checkout (0.2.15). LIB_ROOT: the folder that
    holds `nfua_common` (default: where this one was loaded from)."""
    return os.path.basename(os.path.normpath(lib_root or root())) in _PACKAGE_DIRS


def apps_dir(environ=None, lib_root=None):
    """The folder that holds the shell's project folders (<apps> in the docs): $NFUA_APPS_DIR, else
    /usr/lib/nfua when the library was loaded from an installed package (0.2.15; never mixed with
    dev folders), else the folder the library's own checkout sits in (a worktree such as
    nfua-common-dev counts as the same place). No user name or folder name is built in."""
    env = os.environ if environ is None else environ
    given = env.get(APPS_ENV)
    if given:
        return os.path.abspath(os.path.expanduser(given))
    r = lib_root or root()
    if installed(r):
        return INSTALLED_APPS_DIR
    return os.path.dirname(os.path.normpath(r))


def project_folder(new, apps=None):
    """<apps>/NEW, or (during the move) the first old folder that exists; None when none does."""
    apps = apps or apps_dir()
    for n in all_names("folder", new):
        p = os.path.join(apps, n)
        if os.path.isdir(p):
            return p
    return None


_mirrored = _snapshot()
