"""Finding the shared library and the sibling programs. Standard library only, no Qt: every
started file (run.py, tests) imports this module first.

The library: $NFUA_COMMON, else `nfua-common` next to this repo (the ONE way of the library
README), else the first folder next to this repo that holds a `nfua_common` package (a worktree
`*-dev` comes after the main folder), else system sys.path."""

import glob
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
APPS = os.path.dirname(REPO)


def _library():
    given = os.environ.get("NFUA_COMMON")
    if given and os.path.isdir(os.path.join(given, "nfua_common")):
        return given
    p = os.path.join(APPS, "nfua-common")
    if os.path.isdir(os.path.join(p, "nfua_common")):
        return p
    found = sorted(os.path.dirname(os.path.dirname(f))
                   for f in glob.glob(os.path.join(APPS, "*", "nfua_common", "__init__.py")))
    found.sort(key=lambda p: (p.endswith("-dev"), p))
    if found:
        return found[0]
    return None


LIBRARY = _library()
if REPO in sys.path:
    sys.path.remove(REPO)
sys.path.insert(0, REPO)
if LIBRARY:
    if LIBRARY in sys.path:
        sys.path.remove(LIBRARY)
    sys.path.insert(1, LIBRARY)
