"""Finds the shared library before any `nfua_common` import (standard library only: run.py,
app.py and install.py import this first).

Order: $NFUA_COMMON; `nfua-common` next to this app; any sibling project folder next to this app
that holds the `nfua_common` package (not `-dev` first). A packaged library on Python's normal
import path needs none."""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APPS = os.path.dirname(HERE)


def _has(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library():
    env = os.environ.get("NFUA_COMMON")
    if _has(env):
        return env
    cand = os.path.join(APPS, "nfua-common")
    if _has(cand):
        return cand
    try:
        names = sorted(os.listdir(APPS), key=lambda n: (n.endswith("-dev"), n))
    except OSError:
        names = []
    for name in names:
        d = os.path.join(APPS, name)
        if _has(d):
            return d
    return None


LIB = library()
if LIB and LIB not in sys.path:
    sys.path.insert(0, LIB)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
