"""Finding the library (the ONE way of nfua_common), kept in one toolkit-free module so a light
front end can import it first. Import this before any nfua_common import."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# the library's sibling checkout next to this repository; a packaged library on the normal import path
# needs neither this nor $NFUA_COMMON
DEFAULT = os.path.join(os.path.dirname(ROOT), "nfua-common")
LIB = os.environ.get("NFUA_COMMON") or DEFAULT
if (LIB != DEFAULT or os.path.isdir(LIB)) and LIB not in sys.path:
    sys.path.insert(0, LIB)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

LIBRARY = "0.2.47"              # needs nfua_common.airplane, automation (0.2.47 M-126), qt.crash
import nfua_common  # noqa: E402
nfua_common.require(1, LIBRARY)
