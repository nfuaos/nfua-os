"""The password of an encrypted backup, kept in the user's keyring (Secret Service, through
`secret-tool`), never in a file of this program.

Tests set $NFUA_BACKUP_SECRET_TOOL to a stand-in with the same command line (store / lookup /
clear); inside a test harness without it nothing is stored or read, so a test can never reach the
real keyring.
"""
import os
import shutil
import subprocess

from . import APP, DISPLAY_NAME, safety

ATTR = ("application", APP)


class Unavailable(Exception):
    pass


def tool():
    v = os.environ.get("NFUA_BACKUP_SECRET_TOOL")
    if v:
        return v
    if safety.in_harness():
        raise Unavailable("test harness without a stand-in keyring: the real keyring is never used")
    b = shutil.which("secret-tool")
    if not b:
        raise Unavailable("secret-tool is not installed. Install the libsecret-tools package so the "
                          "password can be kept in the keyring.")
    return b


def lookup(key):
    """The password for repository `key`, or None."""
    try:
        r = subprocess.run([tool(), "lookup", ATTR[0], ATTR[1], "repository", key], capture_output=True,
                           timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise Unavailable(str(e))
    if r.returncode != 0:
        return None
    pw = r.stdout.decode("utf-8", "replace")
    return pw if pw else None


def store(key, password, label=None):
    safety.require()
    if not password:
        raise ValueError("an empty password is not allowed")
    try:
        r = subprocess.run([tool(), "store", "--label", label or "%s: encrypted backup" % DISPLAY_NAME,
                            ATTR[0], ATTR[1], "repository", key], input=password.encode("utf-8"),
                           capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise Unavailable(str(e))
    if r.returncode != 0:
        raise Unavailable(r.stderr.decode("utf-8", "replace").strip() or "the keyring refused the password")


def clear(key):
    safety.require()
    try:
        subprocess.run([tool(), "clear", ATTR[0], ATTR[1], "repository", key], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise Unavailable(str(e))
