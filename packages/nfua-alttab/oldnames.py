"""Legacy names of the switcher before the rename (when a transition table is installed).

When `nfua-shell/legacy-names.txt` is present in the apps directory (or `$NFUA_APPS_DIR`):
- the legacy environment variables `<OLD_ENV>_*` are read when `NFUA_ALTTAB_*` is not set;
- the legacy settings folder `~/.config/<OLD>` is COPIED once to `~/.config/nfua/alttab`
  (never moved or deleted here; install.py renames the old copy to `<OLD>.migrated-<date>`,
  its undo puts it back);
- legacy runtime files (socket `<runtime>/<OLD><display>.sock`, lifetime lock, Task View state
  file `<runtime>/<OLD>-taskview.state`) are never created, served or written any more. A stale
  one an older build left behind is removed once at the start while nobody holds the old lock
  (retire_runtime).
When no transition table is installed, every helper here is a safe no-op.
"""
import os

from nfua_common import apps, instance, legacy, paths

APP = "nfua-alttab"
NEW_ENV = "NFUA_ALTTAB"
CONF = "alttab"                     # ~/.config/nfua/alttab


def old_name(environ=None):
    """Legacy command / folder / unit / runtime file prefix from the transition table, or None."""
    env = os.environ if environ is None else environ
    olds = [n for n in apps.names(APP, "folder", apps_dir=env.get(legacy.APPS_ENV)) if n != APP]
    return olds[0] if olds else None


def old_env_prefix(environ=None):
    """Legacy prefix of the environment variables, or None."""
    old = old_name(environ)
    return old.upper() if old else None


def getenv(what, default=None, environ=None):
    """$NFUA_ALTTAB_<WHAT>, else the legacy $<OLD_ENV>_<WHAT> (empty counts as not set)."""
    env = os.environ if environ is None else environ
    v = env.get("%s_%s" % (NEW_ENV, what))
    if v:
        return v
    old_env = old_env_prefix(env)
    if old_env:
        v = env.get("%s_%s" % (old_env, what))
        if v:
            return v
    return default


def with_new_env(env):
    """ENV with every legacy variable also under its new name when that one is not set."""
    out = dict(env)
    old_env = old_env_prefix(env)
    if not old_env:
        return out
    for k, v in env.items():
        if k.startswith(old_env + "_"):
            out.setdefault(NEW_ENV + k[len(old_env):], v)
    return out


def old_config_dir(environ=None):
    old = old_name(environ)
    if not old:
        return None
    env = os.environ if environ is None else environ
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".config")
    return os.path.join(base, old)


def migrate(environ=None):
    """Once: copy the legacy settings folder to ~/.config/nfua/alttab (see paths.migrate). Nothing
    when the settings file comes from the environment (tests) or no legacy name is configured.
    Never stops the start: a failed copy is reported in the result and tried again next time."""
    if getenv("CONFIG", environ=environ):
        return {"done": False, "why": "config file from the environment"}
    old_dir = old_config_dir(environ)
    if not old_dir:
        return {"done": False, "why": "no legacy name"}
    try:
        return paths.migrate(CONF, old_dir, environ=environ)
    except (OSError, RuntimeError) as e:          # RuntimeError: paths.RealHome inside a test
        return {"done": False, "why": "failed: %s" % e}


def old_state_paths(environ=None):
    """The Task View state file of the legacy name (none when absent or env overrides: tests)."""
    env = os.environ if environ is None else environ
    old = old_name(env)
    if not old or getenv("TASKVIEW_STATE_FILE", environ=env):
        return []
    return [os.path.join(env.get("XDG_RUNTIME_DIR") or "/tmp", old + "-taskview.state")]


def retire_runtime(files):
    """Remove stale runtime files of the legacy name (FILES: socket, lock, state file; nothing else).
    Only when no process holds the legacy lock (an older build still running keeps its files) and
    only plain files / sockets of our own, never a link or a folder. Returns the removed paths."""
    if not files:
        return []
    locks = [f for f in files if f.endswith(".lock")]
    for lk in locks:
        try:
            if instance.lock_pid(path=lk) is not None:
                return []
        except OSError:
            return []
    gone = []
    for f in files:
        try:
            st = os.lstat(f)
        except OSError:
            continue
        import stat
        if st.st_uid != os.getuid() or not (stat.S_ISREG(st.st_mode) or stat.S_ISSOCK(st.st_mode)):
            continue
        try:
            os.unlink(f)
            gone.append(f)
        except OSError:
            pass
    return gone
