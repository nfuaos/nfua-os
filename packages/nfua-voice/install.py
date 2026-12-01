#!/usr/bin/env python3
"""Install Voice Commands (user space only), or stage the distro package layout (`--system --destdir DIR`).

    install.py            ~/.local/bin/nfua-voice (a link to nfua-voice in this folder). No old
                          command name is created (an old link already there is left alone; a
                          shortcut on an old name is still recognised) and the old settings folder
                          (aliases.conf) is copied once to ~/.config/nfua/voice. The shortcuts of the
                          `keys` setting (default Super+C, every keyboard has it, and Menu) are bound
                          as Xfce shortcuts when they are free; one that already runs Voice Commands
                          is kept as it is, one that runs something else is left alone (hotkeys.py).
                          No menu entry, no autostart.
    install.py --undo     puts back exactly what install.py changed (the settings copy stays)
    install.py --status   what is installed
    install.py --system --destdir DIR
                          stage the NFUA OS package layout under DIR (contract K1): code in
                          DIR/usr/lib/nfua/nfua-voice and launcher DIR/usr/bin/nfua-voice; zero
                          models or virtual environments are ever staged.

The daemon uses the shared speech engine (nfua-dictate --speech-engine); nothing is downloaded here.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402  (finds the library)
import hotkeys  # noqa: E402
import settings  # noqa: E402
from nfua_common import installer  # noqa: E402

APP = wire.APP
SYSTEM_SKIP = (".venv", "venv", "models", "shots", "build", "./install.py")
SYSTEM_SKIP_GLOBS = installer.CODE_SKIP_GLOBS + ("*.pt", "*.pth", "*.bin", "*.gguf", "*.onnx", "*.safetensors")


def ins():
    return hotkeys.ins()


def names():
    """Every command name a shortcut may run Voice Commands by (the new one and the old ones)."""
    return hotkeys.names()


def bind(i):
    """The `keys` setting's shortcuts -> ~/.local/bin/nfua-voice (free ones only; hotkeys.py)."""
    return hotkeys.bind(i, settings.value("keys"), i.bin(APP))


def install():
    wire.migrate_settings()              # the one-time settings copy, before the state file makes the new folder
    i = ins()
    i.link(i.bin(APP), os.path.join(HERE, APP))
    for line in hotkeys.summary(bind(i)):
        i.say("shortcut " + line)
    i.finish()
    return True


def undo():
    return ins().undo()


def files():
    """--status of the installed files. An old command link recorded by an install from before
    the new names, now moved away, is "retired" (never created again; --undo may put it back)."""
    i = ins()
    olds = {i.bin(o) for o in wire.old_names()}
    return {path: ("retired" if path in olds and state == "missing" else state) for path, state in i.status()}


def status():
    keys = hotkeys.parse(settings.value("keys"))
    print(json.dumps({"files": files(), "settings": wire.config_dir(migrate=False),
                      "whisper_python": wire.whisper_python(),
                      "shortcuts": hotkeys.plan(keys, names()) if hotkeys.available() else "no Xfce settings service"},
                     indent=1))
    return True


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage, contract K1):
    stage the distro package layout under DIR only (nothing in HOME or real root, no models/venv)."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=SYSTEM_SKIP_GLOBS)
    st.launcher(APP, script=APP)
    return 0


def main(argv):
    return installer.main_flags(argv, install, undo, status, system=system, app=APP)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
