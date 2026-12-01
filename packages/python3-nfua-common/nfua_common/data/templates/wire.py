"""Finding the shared library (nfua_common 0.2.42 template; copy as <app>/wire.py, change nothing).

No toolkit imports here: every started file imports this module first (`import wire`).

Order:
  1. $NFUA_COMMON, when it holds nfua_common (the test harness, a scratch copy of the library);
  2. the `nfua-common` folder next to this app's folder (a checkout: the apps folder of a
     development PC, where a `-dev` worktree sits beside its main folder too);
  3. nothing: the installed library (python3-nfua-common in dist-packages) is imported as it is,
     and the apps folder is /usr/lib/nfua (nfua_common.legacy.apps_dir).
No user name, home folder or folder layout of one PC is built in.
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    """The checkout of the library to put on sys.path, or None (use the installed one)."""
    env = os.environ.get("NFUA_COMMON")
    if _has_lib(env):
        return env
    beside = os.path.join(os.path.dirname(HERE), "nfua-common")
    if _has_lib(beside):
        return beside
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


setup()
