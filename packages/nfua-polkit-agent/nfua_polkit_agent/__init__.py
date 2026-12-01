"""NFUA OS Polkit Authentication Agent (`nfua-polkit-agent`)."""
import ctypes
import os
import resource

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

_PR_SET_DUMPABLE = 4


def is_test_mode(entry=None):
    """True only when test switches are permitted (not packaged under /usr/) and harness/non-:0 env + NFUA_POLKIT_TEST=1 are active."""
    from nfua_common import paths

    if not paths.allow_test_switches(entry=entry):
        return False
    if paths.test_env("NFUA_POLKIT_TEST", entry=entry) != "1":
        return False
    if paths.test_env("NFUA_HARNESS", entry=entry):
        return True
    disp = paths.test_env("NFUA_HIDDEN_DISPLAY", entry=entry).strip()
    return bool(disp) and disp.split(".")[0] not in ("", ":", ":0")


def harden_memory(force=False, entry=None):
    """Disable core dumps and ptrace/dumpability when handling secrets outside a test harness.

    Packaged binaries under `/usr/` always harden even if harness env markers are present.
    """
    from nfua_common import paths

    if not force and paths.allow_test_switches(entry=entry):
        return False
    ok = True
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (OSError, ValueError):
        ok = False
    try:
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        if libc.prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
            ok = False
    except OSError:
        ok = False
    return ok


def wipe_bytearray(buf):
    """Overwrite a mutable bytearray buffer with zeroes in place."""
    if isinstance(buf, bytearray) and len(buf):
        for i in range(len(buf)):
            buf[i] = 0

