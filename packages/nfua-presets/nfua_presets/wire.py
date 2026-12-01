"""Finding the shared library (no toolkit imports here: run.py loads this first).

Order: $NFUA_COMMON; the apps folder's `nfua-common`; else Python's installed `nfua_common`
package.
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
    cand = os.path.join(os.path.dirname(HERE), "nfua-common")
    if _has_lib(cand):
        return cand
    return None


def setup():
    lib = library_dir()
    if lib:
        if lib not in sys.path:
            sys.path.insert(0, lib)
        os.environ.setdefault("NFUA_COMMON", lib)
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    return lib



LIBRARY = "0.2.36"      # nfua_common.gpu: real GPUs, driver_family, the sleeping-NVIDIA rules (no app-side copy)


def require():
    import nfua_common
    return nfua_common.require(1, LIBRARY)


setup()
require()
