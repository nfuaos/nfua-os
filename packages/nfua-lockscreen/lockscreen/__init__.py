"""nfua-lockscreen: the lock screen on xsecurelock (look, settings, lock runner).

Names: APP is the command, the user units, the process name and the lifetime-lock names;
FILES is the folder name under the shell's XDG folders (~/.config/nfua/lockscreen,
~/.local/state/nfua/lockscreen, ~/.cache/nfua/lockscreen, $XDG_RUNTIME_DIR/nfua/lockscreen).
The library is found here (no other module names its folder)."""
import os
import sys

APP = "nfua-lockscreen"
FILES = "lockscreen"
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
LIB = "nfua-common"


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    """$NFUA_COMMON; `nfua-common` next to this repo; else any non -dev sibling holding nfua_common;
    None on an installed system (uses dist-packages)."""
    env_dir = os.environ.get("NFUA_COMMON")
    if _has_lib(env_dir):
        return env_dir
    apps = os.path.dirname(ROOT)
    beside = os.path.join(apps, LIB)
    if _has_lib(beside):
        return beside
    try:
        names = sorted(os.listdir(apps))
    except OSError:
        return None
    for n in names:
        if not n.endswith("-dev") and _has_lib(os.path.join(apps, n)):
            return os.path.join(apps, n)
    return None


def setup():
    lib = library_dir()
    if not _has_lib(lib):        # an installed system: the packaged library (dist-packages) is imported
        return None
    if lib not in sys.path:
        sys.path.insert(0, lib)
    os.environ.setdefault("NFUA_COMMON", lib)
    return lib


setup()


def env(name, default=None, environ=None):
    """Our own variable NFUA_LOCKSCREEN_<name>."""
    e = os.environ if environ is None else environ
    v = e.get("NFUA_LOCKSCREEN_" + name)
    return default if v is None else v


def old_names():
    """The app's old names (command = folder = lock name) from the library's transition table;
    empty once the move is finished."""
    try:
        from nfua_common import apps
        return [n for n in apps.names(APP, "folder")[1:] if n != APP]
    except (ImportError, AttributeError, OSError, ValueError):
        return []


def holder(suffix=""):
    """Pid holding the lifetime lock APP+suffix or an old name's (an older copy), else None."""
    from nfua_common import instance
    for name in [APP] + old_names():
        pid = instance.lock_pid(name + suffix)
        if pid is not None:
            return pid
    return None


def take(suffix=""):
    """Take the lifetime lock APP+suffix. An older copy that still holds an old name's lock makes it
    refuse too (asked only, never taken: no runtime file of the old name is created any more, audit
    H-29); a stale old-name lock file nobody holds is removed once (retire_old_locks). Returns the
    list of fds, or None when a copy runs."""
    from nfua_common import instance
    for name in old_names():
        if instance.lock_pid(name + suffix) is not None:
            return None
    fd = instance.lock(APP + suffix, wait=0)
    if fd is None:
        return None
    retire_old_locks(suffix)
    return [fd]


def retire_old_locks(suffix=""):
    """Remove the lock files of the old names (APP's name before the rename + suffix) that nobody
    holds: what an older build left in the runtime folder. Only plain files of this user. Returns
    the removed paths."""
    import stat
    from nfua_common import instance
    gone = []
    for name in old_names():
        path = instance.lock_path(name + suffix)
        try:
            st = os.lstat(path)
            if st.st_uid != os.getuid() or not stat.S_ISREG(st.st_mode) or instance.lock_pid(path=path) is not None:
                continue
            os.unlink(path)
            gone.append(path)
        except OSError:
            continue
    return gone
