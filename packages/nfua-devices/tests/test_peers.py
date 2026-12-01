#!/usr/bin/env python3
"""Device Manager is found through the library's `apps` helper, under its new name or its old one:
a fake <apps> folder (with its own shell table) and a fake PATH, one with only the old folder and
command, one with only the new ones. Nothing real is read or run."""

import os
import stat
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nfua_devices import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_devices import peers  # noqa: E402

t = Checks("peers")
for v in ("NFUA_DEVICES_DEVMGR_DIR", "NFUA_DEVICES_DEVMGR_CMD"):
    os.environ.pop(v, None)
root = tempfile.mkdtemp(prefix="peers-", dir=os.environ.get("W") or None)


def world(name, folder, command):
    """<root>/<name>: apps/<shell>/legacy-names.txt, apps/<folder>/{hw,run}.py, bin/<command>, home."""
    base = os.path.join(root, name)
    apps_dir, bin_dir, home = (os.path.join(base, d) for d in ("apps", "bin", "home"))
    os.makedirs(os.path.join(apps_dir, "nfua-shell"))
    with open(os.path.join(apps_dir, "nfua-shell", "legacy-names.txt"), "w") as f:
        f.write("folder     nfua-devmgr          win10devmgr\n")
    os.makedirs(os.path.join(apps_dir, folder))
    for fn in ("hw.py", "run.py"):
        open(os.path.join(apps_dir, folder, fn), "w").close()
    os.makedirs(bin_dir)
    os.makedirs(home)
    exe = os.path.join(bin_dir, command)
    with open(exe, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(exe, stat.S_IRWXU)
    os.environ.update(NFUA_APPS_DIR=apps_dir, PATH=bin_dir, HOME=home)
    return os.path.join(apps_dir, folder), exe


saved = {k: os.environ.get(k) for k in ("NFUA_APPS_DIR", "PATH", "HOME")}
try:
    for name, folder, command in (("old-only", "win10devmgr", "win10devmgr"),
                                  ("new-only", "nfua-devmgr", "nfua-devmgr")):
        want_dir, want_exe = world(name, folder, command)
        t.eq(peers.devmgr_dir(), want_dir, "%s: Device Manager's folder is %s" % (name, folder))
        t.eq(peers.devmgr_command(), [want_exe], "%s: its command is %s" % (name, command))
        t.eq(peers.devmgr_command("/sys/x"), [want_exe, "--device", "/sys/x"], "%s: --device passed" % name)
        os.remove(want_exe)
        t.eq(peers.devmgr_command(), [sys.executable, os.path.join(want_dir, "run.py")],
             "%s: no command -> its folder's run.py" % name)
    os.environ["NFUA_DEVICES_DEVMGR_DIR"] = os.path.join(root, "nowhere")
    t.eq(peers.devmgr_dir(), None, "$NFUA_DEVICES_DEVMGR_DIR without hw.py -> None")
    os.environ["NFUA_DEVICES_DEVMGR_DIR"] = want_dir
    t.eq(peers.devmgr_dir(), want_dir, "$NFUA_DEVICES_DEVMGR_DIR wins")
finally:
    os.environ.pop("NFUA_DEVICES_DEVMGR_DIR", None)
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
sys.exit(t.finish())
