#!/usr/bin/env python3
"""Install Game Mode (user space only, no root).

    install.py            ~/.local/bin/nfua-gamemode, nfua-gamemode.desktop (menu: Game Mode),
                          the icon, and the hotkey Win+G -> nfua-gamemode --toggle.
                          No old name is created any more (rename phase 4, wave 2c): an old
                          command link or old menu entry that is still there is left alone (the
                          coordinator's cleanup owns removing them).
    install.py --undo     turns Game Mode off (and its automatic mode, if switched on) and removes
                          exactly what install.py put there
                          (and restores the old files and the hotkey's old command)
    install.py --status   what is installed
"""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                # noqa: E402,F401  (finds the shared library)
from nfua_common import installer          # noqa: E402

APP = "nfua-gamemode"
SIZES = (16, 24, 32, 48, 64, 128)
HOTKEY = "<Super>g"


def icons():
    """PNG file per size: the user's set picture carried in icons/app (slot gamemode.app), copied as is."""
    import appicon
    have = appicon.files()
    return {s: have[s] for s in SIZES}


def install():
    ins = installer.Installer(APP, here=HERE)
    ins.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])     # wire.py finds the library
    keys = dict(Name="Game Mode", GenericName="Game Mode",
                Comment="Freeze background apps and split the CPU halves while a game runs; compare frame times",
                Exec=ins.bin(APP), Icon=APP, Terminal=False, StartupNotify=False,
                Categories="Game;System;", Keywords="game;mode;gaming;benchmark;fps;mangohud;",
                StartupWMClass=APP)
    ins.desktop_entry(APP, **keys)
    for s, path in icons().items():
        ins.icon_file(APP, s, path)
    ins.xfce_hotkey(HOTKEY, ins.bin(APP) + " --toggle")
    ins.finish()
    return True


def undo():
    subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--off"], capture_output=True, timeout=30)
    try:                                   # the automatic mode's autostart entry and running copy
        import auto
        if os.path.exists(auto.autostart_path()) or auto.running():
            auto.enable(False)
    except Exception as e:                 # noqa: BLE001
        print("automatic mode not switched off:", e)
    return installer.Installer(APP, here=HERE).undo()


def status():
    ins = installer.Installer(APP, here=HERE)
    print(json.dumps({"files": dict(ins.status()), "hotkey": ins.hotkey_status()}, indent=1, default=str))
    return True


ENTRY = dict(Name="Game Mode", GenericName="Game Mode",
             Comment="Freeze background apps and split the CPU halves while a game runs; compare frame times",
             Terminal=False, StartupNotify=False, Categories="Game;System;",
             Keywords="game;mode;gaming;benchmark;fps;mangohud;", StartupWMClass=APP)


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage, contract K1): the files of the
    package nfua-gamemode under DIR only. Code -> /usr/lib/nfua/nfua-gamemode, the command
    /usr/bin/nfua-gamemode, the menu entry and the carried icon PNGs (byte for byte). Game Mode is
    OFF in the package: no sign-in entry, no unit, nothing enabled; it turns on only when the user
    asks (Win+G, the switch in the window, the launch option, or the automatic mode the user ticks:
    that one writes the user's own sign-in entry). The Win+G key is a [[hotkey]] row of
    packaging/package.toml (the session's shortcut table), not an xfconf edit. Not shipped: tests,
    packaging, install.py."""
    st.code(extra_skip=("packaging", "shots"), skip_globs=installer.CODE_SKIP_GLOBS + ("install.py", ".git"))
    st.launcher(APP)
    st.desktop_entry(APP, Exec=APP, Icon=APP, **ENTRY)
    for s, path in icons().items():
        st.icon_file(APP, s, path)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
