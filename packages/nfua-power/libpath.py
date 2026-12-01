"""Locate the shared nfua_common library checkout when running from the source tree."""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APPS = os.path.dirname(HERE)


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    """The shared library's folder: $NFUA_COMMON; `nfua-common` next to this repo; else any sibling
    folder holding `nfua_common/__init__.py` (non-`-dev` first); else system `nfua_common`."""
    env_lib = os.environ.get("NFUA_COMMON")
    if _has_lib(env_lib):
        return env_lib
    cand = os.path.join(APPS, "nfua-common")
    if _has_lib(cand):
        return cand
    try:
        names = sorted(os.listdir(APPS))
    except OSError:
        names = []
    for n in names:
        d = os.path.join(APPS, n)
        if not n.endswith("-dev") and _has_lib(d):
            return d
    return env_lib


def ensure():
    """Prepend library_dir() to sys.path when present and not already listed."""
    lib = library_dir()
    if lib and lib not in sys.path:
        sys.path.insert(0, lib)
    return lib


ensure()
