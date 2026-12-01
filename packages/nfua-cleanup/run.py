#!/usr/bin/env python3
"""Disk Cleanup (nfua-cleanup). Command line in nfua_cleanup/cli.py; no Qt is loaded for it."""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def _library_dir():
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
    return ""


_lib = _library_dir()
if _lib:
    sys.path.insert(1, _lib)

from nfua_cleanup import cli   # noqa: E402

if __name__ == "__main__":
    rc = cli.main(sys.argv[1:])
    if rc is None:
        from nfua_cleanup.ui import app
        rc = app.main(sys.argv[1:])
    sys.exit(rc)
