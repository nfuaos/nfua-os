"""Finding the shared library (no toolkit imports here: run.py loads this first).

Order: $NFUA_COMMON; the apps folder's `nfua-common`; else any other folder next to this
repo that holds `nfua_common/__init__.py` (not a `-dev` worktree). The last step covers the
time before the live switch gives the library its new folder name, and the test runner's
exported tree, without naming any old folder here.
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))     # the repo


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
    return None


def setup():
    if HERE in sys.path:
        sys.path.remove(HERE)
    sys.path.insert(0, HERE)
    lib = library_dir()
    if lib:
        if lib in sys.path:
            sys.path.remove(lib)
        sys.path.insert(1, lib)
        os.environ.setdefault("NFUA_COMMON", lib)
    return lib


setup()
