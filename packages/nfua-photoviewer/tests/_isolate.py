"""Import first in every offscreen suite: re-runs the suite under its own private session bus, runtime
folder and throwaway HOME, so it never touches the real bus, portal, fontconfig cache or home.

Sets REAL_HOME (the shared corpus lives in REAL_HOME/.cache/nfua-photoviewer-test) and NFUA_PV_BOX (a private
scratch folder, removed when the suite ends)."""
import os
import pwd
import shutil
import subprocess
import sys
import tempfile

REAL_HOME = os.environ.get("REAL_HOME") or pwd.getpwuid(os.getuid()).pw_dir
ROOT = os.path.join(REAL_HOME, ".cache", "nfua-photoviewer-test")


def _reexec():
    box = tempfile.mkdtemp(prefix="pvtest-")
    os.makedirs(os.path.join(box, "home"))
    os.makedirs(os.path.join(box, "run"), mode=0o700)
    env = {k: v for k, v in os.environ.items()
           if k not in ("DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS",
                        "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME") and not k.startswith("CLAUDE")}
    env.update(REAL_HOME=REAL_HOME, NFUA_PV_BOX=box, NFUA_PV_ISOLATED="1", HOME=os.path.join(box, "home"),
               XDG_RUNTIME_DIR=os.path.join(box, "run"), QT_NO_XDG_DESKTOP_PORTAL="1", QT_QPA_PLATFORM="offscreen")
    try:
        rc = subprocess.call(["dbus-run-session", "--", sys.executable, *sys.orig_argv[1:]], env=env)
    finally:
        shutil.rmtree(box, ignore_errors=True)
    sys.exit(rc)


if not os.environ.get("NFUA_PV_ISOLATED"):
    _reexec()
BOX = os.environ["NFUA_PV_BOX"]
