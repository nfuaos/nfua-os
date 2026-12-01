"""Where an app keeps its files (0.2.0): `~/.config/nfua/<app>`, `~/.local/share/nfua/<app>`,
`~/.cache/nfua/<app>`, `~/.local/state/nfua/<app>`, `$XDG_RUNTIME_DIR/nfua/<app>`.

    from nfua_common import paths
    cfg = paths.config_dir("taskbar")                       # ~/.config/nfua/taskbar (not created)
    cfg = paths.config_dir("taskbar", create=True)          # made 0700 when missing
    res = paths.migrate("taskbar", "~/.config/<old folder>")    # once, at the app's start
    log = paths.data_dir("eventviewer", "events.db")        # a file inside the folder

`migrate(app, old, kind="config")` is the one-time move of an app's old folder (or file) to the
new place. It COPIES (never moves, never deletes): the old copy stays until the final clean-up,
so an older build of the app, the undo of an install, or a backup still find it. It runs only
when the new folder does not exist yet; the copy is made under a temporary name and renamed into
place, so a crash leaves either nothing or a complete copy. The new folder gets
`.migrated-from` (JSON: old path, time) so a later look can tell where it came from.

The shell-wide files of the library itself (dark / light mode, regional format, scale, font
smoothing) live in the app folder "shell": `shell_file("theme.json")`. While the move to the new
names is not finished, an existing OLD shell folder is used until the new one exists (see
`nfua_common.legacy`, folder rule): apps that are not moved yet still read the old one directly.

Inside a test (0.2.2; a harness marker `$NFUA_HARNESS` / `$NFUA_HIDDEN_DISPLAY` is set) the
account's real home (from the password database) is guarded; `RealHome` is raised instead of a
path, so a test fails loudly instead of writing into the user's own files:
- under a sandbox `$HOME` (nfua_hidden, offscreen.setup): every folder and file must lie in the
  sandbox, in the hidden harness's `$W`, in a `~/.cache/*test*` folder or outside the real
  home (an `XDG_*_HOME` left pointing at the real one, as `XDG_STATE_HOME` once did, raises);
- under a harness that keeps the real `$HOME` (nfua_noscreen / nfua_offscreen,
  offscreen.setup(sandbox=False): their suites read the account's files): paths are given for
  reading (`create=True` of a folder that exists too), but making a new folder there and
  `migrate` raise.
`nfua_hidden --real-home` (read-only tests) sets `$NFUA_TEST_REAL_HOME=1`: then the real home is
returned, except with `create=True`.
"""
import json
import os
import re
import shutil
import sys
import time

from nfua_common import legacy

ROOT = "nfua"                   # the one folder under every XDG base
SHELL = "shell"                 # the library's own app name for the shell-wide files
MARK = ".migrated-from"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
MARKERS = ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY")
REAL_HOME_OK = "NFUA_TEST_REAL_HOME"
PACKAGED_PREFIX = "/usr/"


class RealHome(RuntimeError):
    """A path inside the account's real home was asked for inside a test."""


def in_test(environ=None):
    """True when a test harness marker is set (in ENVIRON or in this process's environment)."""
    envs = [os.environ] if environ is None or environ is os.environ else [environ, os.environ]
    return any(legacy.getenv(m, None, e) for e in envs for m in MARKERS)


def is_packaged_entry(entry=None):
    """True when ENTRY (default: `sys.argv[0]`, else `__main__.__file__`) resolves under `/usr/`."""
    if entry is None:
        raw = (sys.argv[0] if sys.argv else "") or ""
        if not raw or raw in ("-c", "-m", "-"):
            main = sys.modules.get("__main__")
            raw = getattr(main, "__file__", "") or ""
    else:
        raw = entry
    if not raw:
        return False
    return os.path.realpath(raw).startswith(PACKAGED_PREFIX)


def allow_test_switches(environ=None, entry=None):
    """True only when `in_test(environ)` is True AND `not is_packaged_entry(entry)`.

    Packaged binaries installed under `/usr/` never honour test environment variables even if
    harness markers are present in the user's environment.
    """
    return bool(in_test(environ)) and not is_packaged_entry(entry)


def test_env(name, default="", environ=None, entry=None):
    """Return environment variable NAME when `allow_test_switches(environ, entry)` is True,
    else DEFAULT. Packaged binaries under `/usr/` always receive DEFAULT."""
    if not allow_test_switches(environ=environ, entry=entry):
        return default
    env = os.environ if environ is None else environ
    val = legacy.getenv(name, None, env)
    return default if val is None else val


def _real_home():
    import pwd
    return os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)     # home-scan: ok (the guard needs the real one)


def _under(path, root):
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def guard(path, environ=None, create=False):
    """PATH, or `RealHome` when it lies in the real home inside a test (see the module text)."""
    if path is None or not in_test(environ):
        return path
    env = os.environ if environ is None else environ
    real = _real_home()
    p = os.path.realpath(os.path.abspath(path))
    if not _under(p, real):
        return path
    allowed = []
    home = env.get("HOME")
    h = os.path.realpath(home) if home else None
    sandboxed = bool(h) and not _under(real, h)           # a sandbox HOME (not the real one, not above it)
    if sandboxed:
        allowed.append(h)
    elif not create or os.path.isdir(p):
        # a harness that keeps the real HOME (nfua_noscreen / nfua_offscreen, offscreen.setup(sandbox=False)):
        # reading the account's files is how those suites work; making a NEW folder there is refused
        return path
    for name in ("W",):
        if env.get(name):
            allowed.append(os.path.realpath(env[name]))
    cache = os.path.join(real, ".cache")
    rel = os.path.relpath(p, cache) if _under(p, cache) else ""
    if rel and rel != "." and "test" in rel.split(os.sep)[0].lower():
        return path
    if any(_under(p, a) for a in allowed):
        return path
    if env.get(REAL_HOME_OK) == "1" and not create:
        return path
    raise RealHome("paths: %s is in the real home of this account, inside a test (%s); refusing it"
                   % (path, "an XDG_*_HOME variable leads out of the sandbox HOME" if sandboxed
                      else "a new folder (create=True) under the real HOME"))


def _check(app):
    if not isinstance(app, str) or not _NAME.match(app) or app in (".", ".."):
        raise ValueError("paths: bad app name %r (letters, digits, . _ -; no folders)" % (app,))
    return app


def base(kind, environ=None):
    """The XDG base folder of KIND ("config", "data", "cache", "state", "runtime")."""
    if kind not in ("config", "data", "cache", "state", "runtime"):
        raise ValueError("paths: unknown kind %r" % (kind,))
    return legacy.xdg_base(kind, environ)


def app_dir(kind, app, *parts, create=False, environ=None):
    """<base of KIND>/nfua/<app>[/parts...]. With `create`, the app folder is made (0700)."""
    b = base(kind, environ)
    if b is None:
        raise RuntimeError("paths: no XDG_RUNTIME_DIR for the runtime folder")
    d = guard(os.path.join(b, ROOT, _check(app)), environ, create)
    if create:
        os.makedirs(d, mode=0o700, exist_ok=True)
    return os.path.join(d, *parts) if parts else d


def config_dir(app, *parts, create=False, environ=None):
    return app_dir("config", app, *parts, create=create, environ=environ)


def data_dir(app, *parts, create=False, environ=None):
    return app_dir("data", app, *parts, create=create, environ=environ)


def cache_dir(app, *parts, create=False, environ=None):
    return app_dir("cache", app, *parts, create=create, environ=environ)


def state_dir(app, *parts, create=False, environ=None):
    return app_dir("state", app, *parts, create=create, environ=environ)


def runtime_dir(app, *parts, create=False, environ=None):
    return app_dir("runtime", app, *parts, create=create, environ=environ)


def shell_dir(kind="config", environ=None):
    """The folder of the library's shell-wide files of KIND (folder rule of nfua_common.legacy)."""
    return guard(legacy.xdg_dir(kind, ROOT + "/" + SHELL, environ), environ)


def shell_file(name, kind="config", environ=None):
    """A shell-wide file of the library, e.g. shell_file("theme.json")."""
    return os.path.join(shell_dir(kind, environ), name)


def migrate(app, old, kind="config", environ=None, now=None):
    """Copy OLD (a folder or a file; `~` allowed) to the new folder of APP once.

    Returns {"done": bool, "why": str, "new": path, "old": path}:
      done=True,  why="copied"         the copy was made now;
      done=False, why="new exists"     the new folder is there already (normal after the first time);
      done=False, why="no old"         nothing to copy (a fresh account): nothing made;
      done=False, why="same"           OLD is the new folder itself.
    A file OLD is copied INTO the new folder under its own name. Raises OSError when the copy
    fails (the new folder is then not there, so the next start tries again)."""
    new = app_dir(kind, app, environ=environ)
    guard(new, environ, create=True)                       # it writes there: never into a real HOME in a test
    old = os.path.abspath(os.path.expanduser(old))
    res = {"done": False, "why": "", "new": new, "old": old}
    if os.path.realpath(old) == os.path.realpath(new):
        res["why"] = "same"
        return res
    if os.path.lexists(new):
        res["why"] = "new exists"
        return res
    if not os.path.lexists(old):
        res["why"] = "no old"
        return res
    parent = os.path.dirname(new)
    os.makedirs(parent, mode=0o700, exist_ok=True)
    tmp = os.path.join(parent, ".%s.migrating-%d" % (os.path.basename(new), os.getpid()))
    if os.path.lexists(tmp):
        _remove(tmp, parent)
    try:
        if os.path.isdir(old) and not os.path.islink(old):
            shutil.copytree(old, tmp, symlinks=True)
        else:
            os.makedirs(tmp, mode=0o700)
            shutil.copy2(old, os.path.join(tmp, os.path.basename(old)), follow_symlinks=False)
        with open(os.path.join(tmp, MARK), "w") as f:
            json.dump({"from": old, "time": int(now if now is not None else time.time())}, f)
        os.rename(tmp, new)
    except BaseException:
        _remove(tmp, parent)
        raise
    res.update(done=True, why="copied")
    return res


RETIRED = ".migrated-"          # 0.2.26: <old>.migrated-<YYYYMMDD>, what an app's install.py leaves of an old folder


def retire(app, old, kind="config", environ=None, now=None):
    """After `migrate` (0.2.26, rebrand phase 4 item 2): rename the OLD folder (or file) to
    `<old>.migrated-<YYYYMMDD>` so nothing reads it by mistake; never deleted. Only when APP's new
    folder exists and records that it was copied from OLD (or is there anyway). Returns the new
    name of OLD, or None when nothing was renamed (no old, no new folder yet, already retired)."""
    old = os.path.abspath(os.path.expanduser(old))
    new = app_dir(kind, app, environ=environ)
    if not os.path.lexists(old) or os.path.islink(old) or not os.path.isdir(new):
        return None
    src = migrated_from(app, kind, environ)
    if src is not None and os.path.realpath(src) != os.path.realpath(old):
        return None                                   # the new folder came from somewhere else
    guard(old, environ)
    stamp = time.strftime("%Y%m%d", time.localtime(now if now is not None else time.time()))
    target, n = old + RETIRED + stamp, 1
    while os.path.lexists(target):
        n += 1
        target = "%s%s%s-%d" % (old, RETIRED, stamp, n)
    os.rename(old, target)
    return target


def unretire(old, environ=None):
    """Undo of `retire` (an app's install.py --undo): the newest `<old>.migrated-*` gets its old
    name back when OLD itself is not there. Returns the restored path or None."""
    old = os.path.abspath(os.path.expanduser(old))
    if os.path.lexists(old):
        return None
    parent, base_name = os.path.dirname(old), os.path.basename(old) + RETIRED
    try:
        found = sorted((n for n in os.listdir(parent) if n.startswith(base_name)),
                       key=lambda n: (n[len(base_name):].split("-")[0], int((n[len(base_name):].split("-") + ["1"])[1] or 1)))
    except OSError:
        return None
    if not found:
        return None
    guard(old, environ)
    os.rename(os.path.join(parent, found[-1]), old)
    return old


def migrated_from(app, kind="config", environ=None):
    """The old path APP's folder was copied from (None when it was not migrated)."""
    try:
        with open(app_dir(kind, app, MARK, environ=environ)) as f:
            return json.load(f).get("from")
    except (OSError, ValueError, AttributeError):
        return None


def _remove(path, parent):
    """Remove our own temporary copy, never anything outside PARENT."""
    real = os.path.realpath(path)
    if os.path.dirname(real) != os.path.realpath(parent) or ".migrating-" not in os.path.basename(real):
        return
    if os.path.isdir(real) and not os.path.islink(path):
        shutil.rmtree(real, ignore_errors=True)
    else:
        try:
            os.unlink(path)
        except OSError:
            pass


# ----------------------------------------------------------------------------- root helpers (0.2.42)
# Where a client finds its root helper and a helper's D-Bus service file points (contract K1):
#   distro (the library runs from an installed package):  /usr/libexec/nfua/<name>
#   development PC (the library runs from a checkout):    /usr/local/libexec/nfua-<app>/<name>
#     (the place every helper installer of this PC uses today; nothing here moves it)
# Clients and helpers ask the same function, so both sides always agree on one system.
HELPER_DIR = "/usr/libexec/nfua"
LOCAL_HELPER_ROOT = "/usr/local/libexec"
LAYOUTS = ("distro", "local")
ENV_HELPER_LAYOUT = "NFUA_HELPER_LAYOUT"        # "distro" | "local": tests (and a staged-tree run)


def _helper_name(name):
    n = os.path.normpath(name or "")
    if not name or n.startswith(("/", "..")) or n in (".", "") or "/../" in "/" + n + "/":
        raise ValueError("paths.helper_path: bad helper name %r (a file name, or sub/name)" % (name,))
    return n


def helper_layout(environ=None, lib_root=None):
    """"distro" when the library was loaded from an installed package (legacy.installed), else
    "local". `$NFUA_HELPER_LAYOUT` (distro | local) overrides it (tests)."""
    env = os.environ if environ is None else environ
    given = env.get(ENV_HELPER_LAYOUT)
    if given in LAYOUTS:
        return given
    return "distro" if legacy.installed(lib_root) else "local"


def helper_path(app, name, layout=None, environ=None, lib_root=None):
    """The absolute path of root helper NAME of APP ("devmgr" or "nfua-devmgr").
        distro: /usr/libexec/nfua/NAME
        local:  /usr/local/libexec/nfua-<app>/NAME   (this PC's helpers, unchanged)
    LAYOUT forces one ("distro" | "local"); default `helper_layout()`. Nothing is checked on disk."""
    app = _check(app)
    folder = app if app.startswith("nfua-") else "nfua-" + app
    n = _helper_name(name)
    lay = layout or helper_layout(environ, lib_root)
    if lay not in LAYOUTS:
        raise ValueError("paths.helper_path: layout %r (one of %s)" % (lay, ", ".join(LAYOUTS)))
    return os.path.join(HELPER_DIR, n) if lay == "distro" else os.path.join(LOCAL_HELPER_ROOT, folder, n)


def helper_paths(app, name, environ=None, lib_root=None):
    """[the place of this layout, the other place]: for a status line that says where it looked."""
    first = helper_layout(environ, lib_root)
    return [helper_path(app, name, lay) for lay in (first, "local" if first == "distro" else "distro")]
