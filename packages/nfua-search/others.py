"""Where the other shell apps are, new names first: their project folder, their command,
a file in their config / cache / runtime folder. Each app moves to its new name on its own day,
so every lookup tries the new name, then any legacy alias from `nfua_common.apps`, and answers
the first that exists (or the new one when neither does)."""
import os
import pwd

HOME = os.path.expanduser("~")           # $HOME: a test's sandbox HOME has no apps (as before)
_REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
_SIBLING_APPS = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
APPS = _SIBLING_APPS if os.path.realpath(HOME) == os.path.realpath(_REAL_HOME) else HOME


def _apps():
    try:
        import libpath  # noqa: F401
        from nfua_common import apps
        return apps
    except Exception:                                    # noqa: BLE001 - no library on the path
        return None


def _legacy():
    try:
        import libpath  # noqa: F401
        from nfua_common import legacy
        return legacy
    except Exception:                                    # noqa: BLE001
        return None


def _new_name(app):
    return app if app.startswith("nfua-") else "nfua-" + app


def _short(app):
    return app[5:] if app.startswith("nfua-") else app


def names(app, kind="folder"):
    """[new name, *legacy names] for APP (short name like 'startmenu' or 'nfua-startmenu')."""
    new = _new_name(app)
    lib = _apps()
    if lib is not None:
        try:
            got = lib.names(new, kind)
            if got:
                return got
        except Exception:                                # noqa: BLE001
            pass
    return [new]


def folder(app):
    """The app's project folder (new name first), or None."""
    nlist = names(app, "folder")
    new = nlist[0]
    lib = _apps()
    dirs = []
    env_dir = os.environ.get("NFUA_APPS_DIR")
    if env_dir:
        dirs.append(env_dir)
    dirs.append(APPS)
    if os.path.isdir("/usr/lib/nfua"):
        dirs.append("/usr/lib/nfua")
    for base in dirs:
        if lib is not None:
            try:
                p = lib.folder(new, apps_dir=base)
                if p:
                    return p
            except Exception:                            # noqa: BLE001
                pass
        for n in nlist:
            p = os.path.join(base, n)
            if os.path.isdir(p):
                return p
    return None


def command(app, home=None):
    """Path of the app's command (new name first): a file in HOME's ~/.local/bin (HOME = $HOME, or
    the given one), else an executable on PATH; else the new name's ~/.local/bin path (which then
    does not exist: the caller says so)."""
    nlist = names(app, "command")
    new = nlist[0]
    home = home or HOME
    local = os.path.join(home, ".local", "bin")
    for n in nlist:                                      # as before the rename: there = installed
        if os.path.isfile(os.path.join(local, n)):
            return os.path.join(local, n)
    lib = _apps()
    if lib is not None:
        try:
            p = lib.command(new, environ=dict(os.environ, HOME=home))
            if p:
                return p
        except Exception:                                # noqa: BLE001
            pass
    for n in nlist:
        for d in (os.environ.get("PATH") or "").split(os.pathsep):
            p = os.path.join(d, n)
            if d and os.path.isfile(p) and os.access(p, os.X_OK):
                return p
    return os.path.join(local, new)


def _xdg(kind):
    if kind == "runtime":
        return os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()
    var, dflt = {"config": ("XDG_CONFIG_HOME", ".config"), "cache": ("XDG_CACHE_HOME", ".cache"),
                 "data": ("XDG_DATA_HOME", os.path.join(".local", "share"))}[kind]
    return os.environ.get(var) or os.path.join(HOME, dflt)


def candidates(app, kind, *parts):
    """[the file in the app's new folder (nfua/<app>), any legacy folder from the transition table]."""
    base = _xdg(kind)
    short = _short(app)
    out = [os.path.join(base, "nfua", short, *parts)]
    leg = _legacy()
    if kind == "runtime" and leg is not None:
        for old in leg.old("runtime", "nfua/" + short):
            p = os.path.join(base, old, *parts)
            if p not in out:
                out.append(p)
    for old in names(app, "folder")[1:]:
        p = os.path.join(base, old, *parts)
        if p not in out:
            out.append(p)
    return out


def app_file(app, kind, *parts):
    """The first of `candidates` that exists, else the new one."""
    c = candidates(app, kind, *parts)
    return next((p for p in c if os.path.exists(p)), c[0])
