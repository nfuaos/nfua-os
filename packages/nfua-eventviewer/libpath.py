"""Finds the shared library (no toolkit imports here): imported first by every started file of this
app (eventviewer.py, watcher.py, inbox.py, install.py, the tests through journal).

Order: $NFUA_COMMON; the sibling `nfua-common` next to this repo; else any other sibling folder
next to this repo that holds `nfua_common/__init__.py` (not a `-dev` worktree); else the system-
installed `nfua_common` package on Python's normal import path.
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APPS = os.path.dirname(HERE)


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    env = os.environ.get("NFUA_COMMON")
    if _has_lib(env):
        return env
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
    return env


LIB = library_dir()
if LIB and LIB not in sys.path:
    sys.path.insert(0, LIB)
if LIB:
    os.environ.setdefault("NFUA_COMMON", LIB)
