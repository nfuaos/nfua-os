"""The programs next door: Device Manager (its read-only hardware model `hw.py`, and the command
that opens it). Read-only use of another app's code, the way System Information does it: the
folder is put on sys.path and `hw` is imported; nothing there is ever written.

Device Manager's folder: $NFUA_DEVICES_DEVMGR_DIR (tests), else the library's
`apps.folder("nfua-devmgr")` (the new folder, else its old name during the rename). Its command:
$NFUA_DEVICES_DEVMGR_CMD (tests), else `apps.command("nfua-devmgr")`, else its folder's run.py."""

import os
import sys

from nfua_devices import wire  # noqa: F401  (puts the library on sys.path)
from nfua_common import apps

DEVMGR_NEW = "nfua-devmgr"


def devmgr_dir():
    given = os.environ.get("NFUA_DEVICES_DEVMGR_DIR")
    p = given or apps.folder(DEVMGR_NEW)
    return p if p and os.path.isfile(os.path.join(p, "hw.py")) else None


_hw = None


def hw():
    """Device Manager's hardware model module, or None when it cannot be found."""
    global _hw
    if _hw is None:
        d = devmgr_dir()
        if not d:
            return None
        if d not in sys.path:
            sys.path.append(d)
        import hw as mod       # noqa: E402  (Device Manager's read-only hardware model)
        _hw = mod
    return _hw


def devmgr_command(device=None):
    """argv that opens Device Manager (at a device's Properties when `device`, a sysfs path,
    is given and Device Manager knows `--device`), or None."""
    given = os.environ.get("NFUA_DEVICES_DEVMGR_CMD")      # tests: a stand-in that records its argv
    exe = given or apps.command(DEVMGR_NEW)
    if exe:
        argv = [exe]
    else:
        d = devmgr_dir()
        if not d or not os.path.isfile(os.path.join(d, "run.py")):
            return None
        argv = [sys.executable, os.path.join(d, "run.py")]
    if device:
        argv += ["--device", device]
    return argv
