"""NFUA OS Polkit Authentication Agent (`nfua-polkit-agent`)."""
import os

APP = "nfua-polkit-agent"
CFG_APP = "polkit-agent"
DISPLAY_NAME = "NFUA Authentication Agent"
VERSION = "0.1.0"
__version__ = VERSION
OBJECT_PATH = "/org/nfua/PolicyKit1/AuthenticationAgent"
IFACE_AGENT = "org.freedesktop.PolicyKit1.AuthenticationAgent"
BUS_AUTHORITY = "org.freedesktop.PolicyKit1"
PATH_AUTHORITY = "/org/freedesktop/PolicyKit1/Authority"
IFACE_AUTHORITY = "org.freedesktop.PolicyKit1.Authority"


def is_test_mode():
    """True only when explicit test flag and harness/non-:0 hidden-display env are active."""
    if os.environ.get("NFUA_POLKIT_TEST") != "1":
        return False
    if os.environ.get("NFUA_HARNESS"):
        return True
    disp = os.environ.get("NFUA_HIDDEN_DISPLAY", "").strip()
    return bool(disp) and disp.split(".")[0] not in ("", ":", ":0")

