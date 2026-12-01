#!/usr/bin/python3
"""Key Binder (NFUA OS): every key binding on a drawn keyboard."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from nfua_keybinder import lib  # noqa: F401,E402  (finds nfua_common)
from nfua_keybinder import cli  # noqa: E402

if __name__ == "__main__":
    sys.exit(cli.main())
