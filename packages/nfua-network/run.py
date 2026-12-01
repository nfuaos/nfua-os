#!/usr/bin/env python3
"""Network Settings (NFUA OS): `nfua-network --help`."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from nfua_network import wire  # noqa: E402,F401
from nfua_network import front  # noqa: E402

if __name__ == "__main__":
    sys.exit(front.main())
