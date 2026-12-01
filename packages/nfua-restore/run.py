#!/usr/bin/env python3
"""Restore points (nfua-restore). Command line in nfua_restore/cli.py; no Qt is loaded for it."""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import libpath   # noqa: E402,F401  (finds nfua_common)

from nfua_restore import cli   # noqa: E402

if __name__ == "__main__":
    rc = cli.main(sys.argv[1:])
    if rc is None:
        from nfua_restore.ui import app
        rc = app.main(sys.argv[1:])
    sys.exit(rc)
