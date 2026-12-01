"""Finds the shared library `nfua_common` (import this module first from every started file).

Order: $NFUA_COMMON, else sibling `nfua-common`, else the folder next to this app that holds the package.
Toolkit-free on purpose."""
import glob
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))   # the repo folder


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    env = os.environ.get("NFUA_COMMON")
    if _has_lib(env):
        return env
    apps = os.path.dirname(HERE)
    first = os.path.join(apps, "nfua-common")
    if _has_lib(first):
        return first
    found = sorted(glob.glob(os.path.join(apps, "*", "nfua_common", "__init__.py")),
                   key=lambda p: ("-dev" in p.split(os.sep)[-3], p))
    if found:
        return os.path.dirname(os.path.dirname(found[0]))
    return None


_d = library_dir()
if _d:
    if _d not in sys.path:
        sys.path.insert(0, _d)
    os.environ.setdefault("NFUA_COMMON", _d)
