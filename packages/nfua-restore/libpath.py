"""The one place that finds the shared library (nfua_common). No toolkit imports: run.py, install.py and the
tests load it first; the root helper never imports it (its modules are standard library only).

Order: $NFUA_COMMON; the apps folder's `nfua-common`; else any other folder next to this repo (or in the
apps folder of this account) that holds `nfua_common/__init__.py`, never a `-dev` worktree. The last step
covers the time before the live switch gives the library its new folder name, without naming an old folder."""

import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))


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


LIB = library_dir()
if LIB:
    if LIB not in sys.path:
        sys.path.insert(1 if sys.path and sys.path[0] == HERE else 0, LIB)
    os.environ.setdefault("NFUA_COMMON", LIB)
