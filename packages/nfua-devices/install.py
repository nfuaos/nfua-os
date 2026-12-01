#!/usr/bin/env python3
"""Install Devices and Printers (user space only; no root part).

    install.py            ~/.local/bin/nfua-devices, nfua-devices.desktop (Settings menu), the
                          window icon (slot devices.app) in each hicolor size, and the autostart
                          entry of the printer watcher (`nfua-devices --watch`: "Printer ready: NAME"
                          the first time a printer is announced). No hotkey.
    install.py --undo     removes exactly what install.py put there
    install.py --status   what is installed
    install.py --system --destdir DIR
                          NFUA OS packaging (contract K1): the package nfua-devices' layout under DIR
                          and nothing else (see system() below)
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_devices import wire  # noqa: E402,F401  (puts the library on sys.path)
from nfua_devices import APP, TITLE  # noqa: E402
from nfua_common import installer  # noqa: E402

SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)


def icons():
    from nfua_common import assets
    from nfua_common.qt import assets as qassets
    from nfua_common.qt import widgets
    _qa = widgets.offscreen_gui_app(APP + "-install")
    m = assets.load(os.path.join(HERE, "assets", "slots.json"))
    out = {}
    for s in SIZES:
        pm = qassets.pixmap(m.resolve("devices.app", s), s, colour="accent")   # like the other apps (M-52)
        if not pm.isNull():
            out[s] = widgets.png_bytes(pm, s)
    del _qa
    return out


def menu_keys(command):
    """The menu entry (the user install and the package): COMMAND = what it runs."""
    return dict(Name=TITLE, GenericName=TITLE,
                Comment="See and manage printers, Bluetooth and USB devices, and monitors",
                Exec=command, Icon=APP, Terminal=False, StartupNotify=False,
                Categories="Settings;HardwareSettings;Printing;",
                Keywords="devices;printers;bluetooth;printer;scanner;usb;eject;queue;",
                StartupWMClass=APP,
                actions={"printers": {"Name": "Printers", "Exec": "%s --printers" % command}})


def watch_keys(command):
    """The printer watcher's login entry (the user install and the package)."""
    return dict(Name="%s printer watcher" % TITLE,
                Comment="Tells when a printer is found on the network or on USB for the first time",
                Exec="%s --watch" % command)


def install():
    ins = installer.Installer(APP, here=HERE)
    ins.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    ins.desktop_entry(APP, **menu_keys(ins.bin(APP)))
    ins.autostart(APP + "-watch", **watch_keys(ins.bin(APP)))
    for s, data in icons().items():
        ins.icon_bytes(APP, s, data)
    ins.finish()
    return True


def undo():
    return installer.Installer(APP, here=HERE).undo()


def status():
    print(json.dumps({"files": dict(installer.Installer(APP, here=HERE).status())}, indent=1))
    return True


# ---------------------------------------------------------------- the package (NFUA OS M3, contract K1)
# install.py --system --destdir DIR: the installed layout under DIR and nothing else (no home folder). The
# code goes to /usr/lib/nfua/nfua-devices; Device Manager's hw.py comes from the nfua-devmgr package
# (/usr/lib/nfua/nfua-devmgr, found through nfua_common.apps.folder). The printer watcher's login entry goes
# to the NFUA session's own autostart folder (/etc/xdg/xdg-nfua/autostart, OnlyShowIn=XFCE;). The icons are
# drawn by the app's own code off screen, as in the user install. The watcher's "already announced" list is
# made per user at its first run.
SYSTEM_SKIP = ("shots", "packaging", "assets/app-icon-licence", "./install.py", "./LICENSE", "./.git")   # .git: a worktree's pointer file


def system(st):
    st.code(extra_skip=SYSTEM_SKIP)
    st.launcher(APP, script="run.py")
    st.desktop_entry(APP, **menu_keys(APP))
    st.autostart(APP + "-watch", **watch_keys(APP))
    for s, data in sorted(icons().items()):
        st.icon_bytes(APP, s, data)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
