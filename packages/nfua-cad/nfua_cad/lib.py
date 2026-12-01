"""Finds the shared library before any `nfua_common` import (standard library only).

Order: $NFUA_COMMON; sibling `nfua-common` next to this app; any other non-`-dev` sibling
project folder next to this app that holds the `nfua_common` package. A packaged library on
the normal import path needs none."""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))      # this app's folder
DEFAULT = os.path.join(os.path.dirname(HERE), "nfua-common")


def _has(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library():
    for d in (os.environ.get("NFUA_COMMON"), DEFAULT):
        if _has(d):
            return d
    parent = os.path.dirname(HERE)
    try:
        for name in sorted(os.listdir(parent)):
            d = os.path.join(parent, name)
            if not name.endswith("-dev") and _has(d):
                return d
    except OSError:
        pass
    return os.environ.get("NFUA_COMMON") or DEFAULT


LIB = library()
if LIB not in sys.path:
    sys.path.insert(0, LIB)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
