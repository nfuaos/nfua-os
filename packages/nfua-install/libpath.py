"""The one place that finds the shared library (nfua_common). No toolkit imports: run.py, install.py and the
tests load it first; the root helper finds nfua_common in dist-packages (packaged) or its bundled copy.

Order: $NFUA_COMMON; the sibling `nfua-common` folder next to this repo; any other sibling folder
holding `nfua_common/__init__.py`, never a `-dev` worktree; else `/usr/lib/python3/dist-packages` when
`nfua_common` is not already importable."""

import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
DIST_PACKAGES = "/usr/lib/python3/dist-packages"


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
    if importlib.util.find_spec("nfua_common") is None and _has_lib(DIST_PACKAGES):
        return DIST_PACKAGES
    return env


LIB = library_dir()
if LIB and LIB not in sys.path:
    sys.path.insert(1 if sys.path and sys.path[0] == HERE else 0, LIB)
if LIB and LIB != DIST_PACKAGES:
    os.environ.setdefault("NFUA_COMMON", LIB)
