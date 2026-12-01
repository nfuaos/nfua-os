"""Finding the shared library and the sibling programs. Standard library only, no Qt: every
started file (paint.py, cfgcli.py, the tests, install.py) imports this module first.

The library: $NFUA_COMMON, else `nfua-common` next to this repo, else any sibling folder next
to this repo that holds a `nfua_common` package (a worktree `*-dev` comes after the main folder),
else the system-installed `nfua_common` package on Python's normal import path."""

import glob
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APPS = os.path.dirname(HERE)
APP = "paint"


def _library():
    given = os.environ.get("NFUA_COMMON")
    if given and os.path.isdir(os.path.join(given, "nfua_common")):
        return given
    p = os.path.join(APPS, "nfua-common")
    if os.path.isdir(os.path.join(p, "nfua_common")):
        return p
    found = sorted(os.path.dirname(os.path.dirname(f))
                   for f in glob.glob(os.path.join(APPS, "*", "nfua_common", "__init__.py")))
    found.sort(key=lambda d: (d.endswith("-dev"), d))
    if found:
        return found[0]
    return given


LIBRARY = _library()
if LIBRARY and LIBRARY not in sys.path:
    sys.path.insert(0, LIBRARY)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
