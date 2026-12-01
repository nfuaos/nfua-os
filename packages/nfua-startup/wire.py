"""Finds the shared library (package `nfua_common`) next to this app's own folder (README "Finding
the library"). Imported first by engine.py and app.py, so every entry (run.py, the login check, the
Task Manager's bridge.py, tests) gets it. No toolkit imports here.

Order: $NFUA_COMMON (when it holds nfua_common), then the library folder `nfua-common` next to
this app's folder, else None (the installed package is used)."""
import os
import sys

_PARENT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def _find():
    for cand in (os.environ.get("NFUA_COMMON"), os.path.join(_PARENT, "nfua-common")):
        if _has_lib(cand):
            return cand
    return None


_LIB = _find()
if _LIB and _LIB not in sys.path:
    sys.path.insert(0, _LIB)
