"""Sysfs/procfs/etc root helper honoring $NFUA_SYSROOT for deterministic read-only tests."""
import os

ENV_SYSROOT = "NFUA_SYSROOT"


def root(env=None):
    e = os.environ if env is None else env
    r = (e.get(ENV_SYSROOT) or "").strip()
    if not r or r == "/":
        return ""
    return r.rstrip("/")


def path(abs_path, env=None):
    r = root(env)
    if not r:
        return abs_path
    return r + "/" + abs_path.lstrip("/")


def read_text(abs_path, default=None, env=None):
    try:
        with open(path(abs_path, env), encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return default


def read_bytes(abs_path, default=None, env=None, limit=None):
    try:
        with open(path(abs_path, env), "rb") as f:
            return f.read() if limit is None else f.read(limit)
    except OSError:
        return default


def listdir(abs_path, env=None):
    try:
        return sorted(os.listdir(path(abs_path, env)))
    except OSError:
        return []


def exists(abs_path, env=None):
    return os.path.exists(path(abs_path, env))


def isfile(abs_path, env=None):
    return os.path.isfile(path(abs_path, env))


def islink(abs_path, env=None):
    return os.path.islink(path(abs_path, env))


def readlink(abs_path, env=None):
    try:
        return os.readlink(path(abs_path, env))
    except OSError:
        return ""


def realpath_under_sysroot(abs_path, env=None):
    """Resolve symlinks within $NFUA_SYSROOT (if set) and return the sysroot-relative path."""
    r = root(env)
    target = path(abs_path, env)
    real = os.path.realpath(target)
    if not r:
        return real
    real_root = os.path.realpath(r)
    if real == real_root:
        return "/"
    if real.startswith(real_root + os.sep):
        return real[len(real_root):]
    return real
