"""Builds the stand-in desktop of the tests in a throwaway folder and points the readers at it.
Nothing outside that folder is read for bindings or written."""
import os
import shutil
import sys
import tempfile

TESTS = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(TESTS)
sys.path.insert(0, REPO)

from nfua_keybinder import lib  # noqa: E402,F401
from nfua_common import legacy  # noqa: E402

XKB = "rules=evdev;model=pc105;layout=us,ua;variant=;options=caps:menu,compose:menu"


def autostart(folder, name, hidden=False):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name + ".desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=%s\nExec=%s\n%s" % (name, name, "Hidden=true\n" if hidden else ""))


def make(base=None, xkb=XKB):
    """Returns the folder; sets the environment of this process."""
    base = base or tempfile.mkdtemp(prefix="nfua-keybinder-fx-", dir=os.environ.get("W") or None)
    fx = os.path.join(TESTS, "fixtures")
    shutil.copytree(os.path.join(fx, "sys"), os.path.join(base, "sys"))
    shutil.copytree(os.path.join(fx, "user"), os.path.join(base, "config"))
    shutil.copytree(os.path.join(fx, "apps"), os.path.join(base, "share"))
    os.makedirs(os.path.join(base, "sysshare"))
    shutil.copy(os.path.join(fx, "apps.toml"), os.path.join(base, "apps.toml"))
    auto = os.path.join(base, "config", "autostart")
    # the keys helper under its OLD name when the library still has one (the alias path)
    old = legacy.old("name", "nfua-keys")
    autostart(auto, old[0] if old else "nfua-keys")
    autostart(auto, "ctrl-shift-layout")
    autostart(auto, "nfua-alttab", hidden=True)
    os.environ.update({
        "XDG_CONFIG_HOME": os.path.join(base, "config"),
        "XDG_CONFIG_DIRS": os.path.join(base, "sys"),
        "XDG_DATA_HOME": os.path.join(base, "share"),
        "XDG_DATA_DIRS": os.path.join(base, "sysshare"),
        "NFUA_KEYBINDER_XFCONF": "files",
        "NFUA_KEYBINDER_APPS_TOML": os.path.join(base, "apps.toml"),
        "NFUA_KEYBINDER_XKB": xkb,
    })
    from nfua_keybinder import catalog
    catalog.programs(reload=True)
    return base
