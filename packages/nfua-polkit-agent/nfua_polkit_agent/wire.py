"""Locate the shared `nfua_common` library (imported first by run.py and install.py)."""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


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
    if _has_lib(lib):
        if lib not in sys.path:
            sys.path.insert(0, lib)
        os.environ.setdefault("NFUA_COMMON", lib)
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    return lib


setup()
