#!/usr/bin/env python3
"""Install Dictation (user space only), or stage the distro package layout (`--system --destdir DIR`).

    install.py            ~/.local/bin/nfua-dictate (a link to nfua-dictate in this folder). No old
                          command name is created (an old link already there is left alone; a
                          shortcut on an old name is still recognised). The start / stop
                          shortcuts of the `keys` setting (default Super+H, every keyboard has it,
                          and Scroll Lock) are bound as Xfce shortcuts when they are free; one that
                          already runs Dictation is kept as it is, one that runs something else is
                          left alone (hotkeys.py). No menu entry, no autostart.
    install.py --undo     puts back exactly what install.py changed
    install.py --status   what is installed
    install.py --speech-engine [--cpu] [--plan]
                          the shared speech engine (user space): ~/.local/share/nfua/speech/venv with
                          faster-whisper (+ CUDA libraries with an NVIDIA GPU) and the models; downloads
                          ~2.6 GB + 1.6-2.9 GB per model: the user's own action, never from an agent
                          session (--plan shows the steps)
    install.py --system --destdir DIR
                          stage the NFUA OS package layout under DIR (contract K1): code in
                          DIR/usr/lib/nfua/nfua-dictate and launcher DIR/usr/bin/nfua-dictate; zero
                          models or virtual environments are ever staged.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402  (finds the library)
import hotkeys  # noqa: E402
import settings  # noqa: E402
import speech_engine as speech_eng  # noqa: E402
from nfua_common import installer  # noqa: E402

APP = wire.APP
PACKAGES = speech_eng.PACKAGES
CUDA_PACKAGES = speech_eng.CUDA_PACKAGES
SYSTEM_SKIP = (".venv", "venv", "models", "shots", "build", "./install.py")
SYSTEM_SKIP_GLOBS = installer.CODE_SKIP_GLOBS + ("*.pt", "*.pth", "*.bin", "*.gguf", "*.onnx", "*.safetensors")


def ins():
    return hotkeys.ins()


def names():
    """Every command name a shortcut may run Dictation by (the new one and the old ones)."""
    return hotkeys.names()


def bind(i):
    """The `keys` setting's shortcuts -> ~/.local/bin/nfua-dictate (free ones only; hotkeys.py)."""
    return hotkeys.bind(i, settings.value("keys"), i.bin(APP))


def install():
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
    py = wire.venv_python()
    keys = hotkeys.parse(settings.value("keys"))
    print(json.dumps({"files": files(), "venv_python": py, "venv": os.path.exists(py),
                      "shortcuts": hotkeys.plan(keys, names()) if hotkeys.available() else "no Xfce settings service"},
                     indent=1))
    return True


def engine_plan(cpu_only=None):
    return speech_eng.engine_plan(cpu_only=cpu_only)


def speech_engine(argv):
    return speech_eng.run(argv, prog="install.py --speech-engine")


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage, contract K1):
    stage the distro package layout under DIR only (nothing in HOME or real root, no models/venv)."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=SYSTEM_SKIP_GLOBS)
    st.launcher(APP, script=APP)
    return 0


def main(argv):
    if argv[:1] == ["--speech-engine"]:
        return speech_engine(argv[1:])
    return installer.main_flags(argv, install, undo, status, system=system, app=APP)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
